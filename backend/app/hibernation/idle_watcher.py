"""Pure idle-hibernation eligibility check and watcher job enqueuing (F5 / M9)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import GhostShipSettings
from app.db.models import Environment
from app.jobs.job_queue import enqueue_job_idempotently
from app.logs.event_stream import record_deployment_event


def is_environment_eligible_for_hibernation(
    env: Environment,
    *,
    now: datetime,
    metrics_stale_after_seconds: int,
) -> tuple[bool, str]:
    if env.scaling_mode != "hibernate":
        return False, "Ghost Mode is not enabled"
    if env.tombstone or env.desired_state != "running":
        return False, f"Desired state is '{env.desired_state}'"
    if env.observed_status != "running":
        return False, f"Observed status is '{env.observed_status}' (not steady running)"
    if env.observation_stale:
        return False, "Observation/metrics are stale; refusing to hibernate"
    if env.in_flight_requests > 0:
        return False, f"{env.in_flight_requests} request(s) currently in flight"
    if env.last_activity_at is None:
        return False, "No activity timestamp recorded yet"

    idle_seconds = (now - env.last_activity_at).total_seconds()
    if idle_seconds < env.idle_threshold_seconds:
        remaining = int(env.idle_threshold_seconds - idle_seconds)
        return False, f"Idle threshold not reached ({remaining}s remaining)"

    if env.last_observed_at is not None:
        obs_age = (now - env.last_observed_at).total_seconds()
        if obs_age > metrics_stale_after_seconds:
            return False, f"Metrics observation too old ({int(obs_age)}s)"

    return True, "eligible"


def scan_and_enqueue_idle_hibernations(
    session: Session,
    settings: GhostShipSettings,
    *,
    now: datetime | None = None,
) -> int:
    current_time = now if now is not None else datetime.now(UTC)
    candidates = (
        session.execute(
            select(Environment).where(
                Environment.scaling_mode == "hibernate",
                Environment.tombstone.is_(False),
                Environment.desired_state == "running",
                Environment.observed_status == "running",
            )
        )
        .scalars()
        .all()
    )

    enqueued = 0
    for env in candidates:
        eligible, _ = is_environment_eligible_for_hibernation(
            env,
            now=current_time,
            metrics_stale_after_seconds=settings.metrics_stale_after_seconds,
        )
        if not eligible:
            continue

        _, created = enqueue_job_idempotently(
            session,
            environment_id=env.id,
            job_type="sleep",
            generation=env.desired_generation,
            idempotency_key=(f"sleep:{env.id}:epoch-{env.wake_epoch}:g{env.desired_generation}"),
            priority=5,
            max_attempts=settings.job_max_attempts,
            payload={"expected_wake_epoch": env.wake_epoch},
        )
        if created:
            enqueued += 1
            record_deployment_event(
                session,
                environment_id=env.id,
                event_type="ghost_sleep_scheduled",
                message="Idle threshold elapsed; scheduled Ghost Mode scale-to-zero job",
                detail={"idle_threshold_seconds": env.idle_threshold_seconds},
            )
    session.commit()
    return enqueued
