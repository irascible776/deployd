"""Durable PostgreSQL job queue (F1): FOR UPDATE SKIP LOCKED, leases, heartbeats, dead-letter."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Deployment, Job
from app.jobs.retry_policy import calculate_retry_backoff_seconds


def _resolve_now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def enqueue_job_idempotently(
    session: Session,
    *,
    environment_id: uuid.UUID,
    job_type: str,
    generation: int,
    idempotency_key: str,
    deployment_id: uuid.UUID | None = None,
    wake_epoch: int | None = None,
    priority: int = 10,
    max_attempts: int = 3,
    payload: dict[str, Any] | None = None,
    commit: bool = False,
) -> tuple[Job, bool]:
    """Insert a job unless idempotency_key already exists. Returns (job, created)."""
    existing = session.execute(
        select(Job).where(Job.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    job = Job(
        environment_id=environment_id,
        deployment_id=deployment_id,
        job_type=job_type,
        generation=generation,
        wake_epoch=wake_epoch,
        priority=priority,
        state="queued",
        max_attempts=max_attempts,
        idempotency_key=idempotency_key,
        payload=payload or {},
    )
    session.add(job)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        deduped = session.execute(
            select(Job).where(Job.idempotency_key == idempotency_key)
        ).scalar_one()
        return deduped, False

    if commit:
        session.commit()
    return job, True


def claim_next_queued_deployment_job(
    session: Session,
    *,
    worker_id: str,
    lease_seconds: int,
    now: datetime | None = None,
) -> Job | None:
    """Atomically claim the highest-priority ready job without blocking peer workers."""
    current_time = _resolve_now(now)
    lease_until = current_time + timedelta(seconds=lease_seconds)

    row = (
        session.execute(
            text(
                """
            WITH candidate AS (
                SELECT id
                FROM jobs
                WHERE state = 'queued'
                  AND available_at <= :now
                ORDER BY priority DESC, available_at ASC, created_at ASC, id ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            )
            UPDATE jobs AS j
            SET state = 'running',
                lease_owner = :worker_id,
                lease_until = :lease_until,
                lease_epoch = j.lease_epoch + 1,
                attempt = j.attempt + 1,
                updated_at = :now
            FROM candidate
            WHERE j.id = candidate.id
            RETURNING j.id
            """
            ),
            {
                "worker_id": worker_id,
                "lease_until": lease_until,
                "now": current_time,
            },
        )
        .mappings()
        .first()
    )

    session.commit()
    if row is None:
        return None

    return session.execute(
        select(Job)
        .where(Job.id == row["id"])
        .execution_options(populate_existing=True)
    ).scalar_one()


def extend_job_lease_heartbeat(
    session: Session,
    *,
    job_id: uuid.UUID,
    worker_id: str,
    lease_epoch: int,
    lease_seconds: int,
    now: datetime | None = None,
) -> bool:
    """Extend lease only when job state, owner, and lease_epoch still match."""
    current_time = _resolve_now(now)
    new_lease_until = current_time + timedelta(seconds=lease_seconds)
    row = session.execute(
        text(
            """
            UPDATE jobs
            SET lease_until = :lease_until,
                updated_at = :now
            WHERE id = :job_id
              AND state = 'running'
              AND lease_owner = :worker_id
              AND lease_epoch = :lease_epoch
              AND lease_until >= :now
            RETURNING id
            """
        ),
        {
            "job_id": job_id,
            "worker_id": worker_id,
            "lease_epoch": lease_epoch,
            "lease_until": new_lease_until,
            "now": current_time,
        },
    ).first()
    session.commit()
    return row is not None


def complete_job_with_fence(
    session: Session,
    *,
    job_id: uuid.UUID,
    worker_id: str,
    lease_epoch: int,
    final_state: str = "succeeded",
    error_code: str | None = None,
    error_message: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Finalize job only if this exact worker and lease_epoch still own the job."""
    current_time = _resolve_now(now)
    row = session.execute(
        text(
            """
            UPDATE jobs
            SET state = :final_state,
                lease_owner = NULL,
                lease_until = NULL,
                last_error_code = :error_code,
                last_error = :error_message,
                updated_at = :now
            WHERE id = :job_id
              AND state = 'running'
              AND lease_owner = :worker_id
              AND lease_epoch = :lease_epoch
              AND lease_until >= :now
            RETURNING id
            """
        ),
        {
            "job_id": job_id,
            "worker_id": worker_id,
            "lease_epoch": lease_epoch,
            "final_state": final_state,
            "error_code": error_code,
            "error_message": error_message,
            "now": current_time,
        },
    ).first()
    session.commit()
    return row is not None


def requeue_job_with_backoff(
    session: Session,
    *,
    job_id: uuid.UUID,
    worker_id: str,
    lease_epoch: int,
    delay_seconds: float,
    error_code: str | None = None,
    error_message: str | None = None,
    decrement_attempt: bool = False,
    now: datetime | None = None,
) -> bool:
    """Return a claimed job back to 'queued' safely (used for retries and env lock contention)."""
    current_time = _resolve_now(now)
    available_at = current_time + timedelta(seconds=delay_seconds)
    attempt_expr = "GREATEST(attempt - 1, 0)" if decrement_attempt else "attempt"

    row = session.execute(
        text(
            f"""
            UPDATE jobs
            SET state = 'queued',
                lease_owner = NULL,
                lease_until = NULL,
                available_at = :available_at,
                attempt = {attempt_expr},
                last_error_code = :error_code,
                last_error = :error_message,
                updated_at = :now
            WHERE id = :job_id
              AND state = 'running'
              AND lease_owner = :worker_id
              AND lease_epoch = :lease_epoch
              AND lease_until >= :now
            RETURNING id
            """
        ),
        {
            "job_id": job_id,
            "worker_id": worker_id,
            "lease_epoch": lease_epoch,
            "available_at": available_at,
            "error_code": error_code,
            "error_message": error_message,
            "now": current_time,
        },
    ).first()
    session.commit()
    return row is not None


def sweep_expired_job_leases(
    session: Session,
    *,
    base_retry_seconds: float = 2.0,
    max_retry_seconds: float = 30.0,
    now: datetime | None = None,
) -> tuple[int, int]:
    """Requeue expired running jobs or move exhausted ones to dead_letter.

    Returns (requeued_count, dead_letter_count).
    """
    current_time = _resolve_now(now)
    expired_jobs = (
        session.execute(
            select(Job)
            .where(Job.state == "running", Job.lease_until < current_time)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        .scalars()
        .all()
    )

    requeued = 0
    dead_lettered = 0
    for job in expired_jobs:
        if job.attempt < job.max_attempts:
            delay = calculate_retry_backoff_seconds(
                job.attempt,
                base_seconds=base_retry_seconds,
                max_seconds=max_retry_seconds,
            )
            job.state = "queued"
            job.lease_owner = None
            job.lease_until = None
            job.available_at = current_time + timedelta(seconds=delay)
            job.last_error_code = "LEASE_EXPIRED"
            job.last_error = "Worker lease expired before completion; job requeued for recovery"
            job.updated_at = current_time
            requeued += 1
        else:
            job.state = "dead_letter"
            job.lease_owner = None
            job.lease_until = None
            job.last_error_code = "LEASE_EXHAUSTED"
            job.last_error = "Worker lease expired after reaching max_attempts"
            job.updated_at = current_time
            if job.deployment_id is not None:
                deployment = session.get(Deployment, job.deployment_id)
                if deployment is not None and deployment.status in (
                    "queued",
                    "validating",
                    "deploying",
                    "verifying",
                ):
                    deployment.status = "failed"
                    deployment.error_code = "JOB_DEAD_LETTER"
                    deployment.error_reason = job.last_error
                    deployment.finished_at = current_time
            dead_lettered += 1

    # Also release any stale environment_locks whose leases have expired.
    session.execute(
        text(
            """
            UPDATE environment_locks
            SET owner_job_id = NULL,
                worker_id = NULL,
                lease_until = NULL,
                updated_at = :now
            WHERE lease_until < :now
            """
        ),
        {"now": current_time},
    )
    session.commit()
    return requeued, dead_lettered


def cancel_queued_jobs_for_older_generations(
    session: Session,
    *,
    environment_id: uuid.UUID,
    min_keep_generation: int,
    reason: str,
) -> int:
    """Cancel queued jobs superseded by a newer generation or closed preview tombstone."""
    result = session.execute(
        text(
            """
            UPDATE jobs
            SET state = 'cancelled',
                last_error_code = 'SUPERSEDED_GENERATION',
                last_error = :reason,
                updated_at = :now
            WHERE environment_id = :env_id
              AND state = 'queued'
              AND generation < :min_gen
            """
        ),
        {
            "env_id": environment_id,
            "min_gen": min_keep_generation,
            "reason": reason,
            "now": utc_now(),
        },
    )
    return int(result.rowcount or 0)


def utc_now() -> datetime:
    return datetime.now(UTC)


def retry_dead_letter_job(session: Session, job_id: uuid.UUID) -> Job | None:
    """Manually requeue a dead_letter job with a fresh retry window."""
    job = session.get(Job, job_id)
    if job is None or job.state != "dead_letter":
        return None
    job.state = "queued"
    job.attempt = 0
    job.available_at = utc_now()
    job.lease_owner = None
    job.lease_until = None
    job.last_error_code = None
    job.last_error = None
    session.commit()
    session.refresh(job)
    return job
