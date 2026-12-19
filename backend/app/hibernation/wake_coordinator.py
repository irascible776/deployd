"""Single-flight wake coordinator for Ghost Mode (F5 / M9).

Guarantees that N concurrent requests hitting a sleeping environment transition
'sleeping -> waking' once and enqueue exactly ONE wake job per wake_epoch.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.models import Environment, Job
from app.jobs.job_queue import enqueue_job_idempotently
from app.logs.event_stream import record_deployment_event


@dataclass(frozen=True)
class WakeRequestResult:
    outcome: str  # 'already_running' | 'wake_initiated' | 'wake_in_progress' | 'not_wakeable'
    environment_status: str
    wake_epoch: int
    job_id: str | None
    retry_after_seconds: int = 0
    reason: str = ""


def request_single_flight_environment_wake(
    session: Session,
    *,
    environment_id: uuid.UUID,
    max_attempts: int = 3,
    retry_after_seconds: int = 3,
    now: datetime | None = None,
) -> WakeRequestResult:
    current_time = now if now is not None else datetime.now(UTC)
    env = session.get(Environment, environment_id)
    if env is None:
        return WakeRequestResult(
            outcome="not_wakeable",
            environment_status="deleted",
            wake_epoch=0,
            job_id=None,
            reason="Environment not found",
        )

    if env.tombstone or env.desired_state in ("stopped", "deleted"):
        return WakeRequestResult(
            outcome="not_wakeable",
            environment_status=env.observed_status,
            wake_epoch=env.wake_epoch,
            job_id=None,
            reason=f"Environment is explicitly {env.desired_state} and will not auto-wake",
        )

    if env.observed_status == "running" and env.desired_state == "running":
        env.last_activity_at = current_time
        session.commit()
        return WakeRequestResult(
            outcome="already_running",
            environment_status="running",
            wake_epoch=env.wake_epoch,
            job_id=None,
            reason="Environment is already running",
        )

    # Atomic single-flight transition: only the FIRST caller matches desired_state='sleeping'.
    updated_row = (
        session.execute(
            text(
                """
            UPDATE environments
            SET desired_state = 'running',
                observed_status = 'waking',
                wake_epoch = wake_epoch + 1,
                last_activity_at = :now,
                updated_at = :now
            WHERE id = :env_id
              AND tombstone = false
              AND desired_state = 'sleeping'
              AND observed_status = 'sleeping'
            RETURNING wake_epoch, desired_generation
            """
            ),
            {"env_id": environment_id, "now": current_time},
        )
        .mappings()
        .first()
    )

    if updated_row is not None:
        new_epoch = int(updated_row["wake_epoch"])
        generation = int(updated_row["desired_generation"])
        job, _ = enqueue_job_idempotently(
            session,
            environment_id=environment_id,
            job_type="wake",
            generation=generation,
            wake_epoch=new_epoch,
            idempotency_key=f"wake:{environment_id}:epoch-{new_epoch}",
            priority=40,
            max_attempts=max_attempts,
            payload={"wake_epoch": new_epoch},
        )
        record_deployment_event(
            session,
            environment_id=environment_id,
            event_type="ghost_wake_initiated",
            message=f"Single-flight wake initiated (wake_epoch={new_epoch})",
            detail={"job_id": str(job.id), "wake_epoch": new_epoch},
        )
        session.commit()
        return WakeRequestResult(
            outcome="wake_initiated",
            environment_status="waking",
            wake_epoch=new_epoch,
            job_id=str(job.id),
            retry_after_seconds=retry_after_seconds,
            reason="Wake job enqueued",
        )

    # Another concurrent caller already initiated the wake! Return the existing wake job.
    session.rollback()
    refreshed = session.get(Environment, environment_id)
    if refreshed is None:
        return WakeRequestResult(
            outcome="not_wakeable",
            environment_status="deleted",
            wake_epoch=0,
            job_id=None,
            reason="Environment no longer exists",
        )
    if refreshed.observed_status == "running" and refreshed.desired_state == "running":
        return WakeRequestResult(
            outcome="already_running",
            environment_status="running",
            wake_epoch=refreshed.wake_epoch,
            job_id=None,
            reason="Environment finished waking",
        )

    existing_job = (
        session.query(Job)
        .filter(
            Job.environment_id == environment_id,
            Job.job_type == "wake",
            Job.wake_epoch == refreshed.wake_epoch,
        )
        .first()
    )
    return WakeRequestResult(
        outcome="wake_in_progress",
        environment_status=refreshed.observed_status,
        wake_epoch=refreshed.wake_epoch,
        job_id=str(existing_job.id) if existing_job else None,
        retry_after_seconds=retry_after_seconds,
        reason="Wake is already in progress",
    )
