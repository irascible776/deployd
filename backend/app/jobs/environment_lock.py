"""Per-environment lease row locking with monotonically increasing fencing epochs (ADR 002).

Unlike session advisory locks, lease rows work safely across pooled connections,
support explicit expiry + heartbeats, and allow conditional DB finalization.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class AcquiredEnvironmentLock:
    environment_id: uuid.UUID
    job_id: uuid.UUID
    worker_id: str
    fence_epoch: int
    lease_until: datetime


def _resolve_now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(UTC)


def try_acquire_environment_lock(
    session: Session,
    *,
    environment_id: uuid.UUID,
    job_id: uuid.UUID,
    worker_id: str,
    lease_seconds: int,
    now: datetime | None = None,
) -> AcquiredEnvironmentLock | None:
    """Attempt to acquire an environment's lease row; returns None if currently held."""
    current_time = _resolve_now(now)
    lease_until = current_time + timedelta(seconds=lease_seconds)

    # Ensure the lease row exists once per environment without clobbering active holders.
    session.execute(
        text(
            """
            INSERT INTO environment_locks (environment_id, fence_epoch, updated_at)
            VALUES (:env_id, 0, :now)
            ON CONFLICT (environment_id) DO NOTHING
            """
        ),
        {"env_id": environment_id, "now": current_time},
    )

    row = (
        session.execute(
            text(
                """
            UPDATE environment_locks
            SET owner_job_id = :job_id,
                worker_id = :worker_id,
                lease_until = :lease_until,
                fence_epoch = fence_epoch + 1,
                updated_at = :now
            WHERE environment_id = :env_id
              AND (
                owner_job_id IS NULL
                OR lease_until < :now
                OR (owner_job_id = :job_id AND worker_id = :worker_id)
              )
            RETURNING environment_id, owner_job_id, worker_id, fence_epoch, lease_until
            """
            ),
            {
                "env_id": environment_id,
                "job_id": job_id,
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

    return AcquiredEnvironmentLock(
        environment_id=row["environment_id"],
        job_id=row["owner_job_id"],
        worker_id=row["worker_id"],
        fence_epoch=int(row["fence_epoch"]),
        lease_until=row["lease_until"],
    )


def renew_environment_lock(
    session: Session,
    lock: AcquiredEnvironmentLock,
    *,
    lease_seconds: int,
    now: datetime | None = None,
) -> bool:
    """Extend lock lease only if job_id, worker_id, and fence_epoch still match."""
    current_time = _resolve_now(now)
    new_lease_until = current_time + timedelta(seconds=lease_seconds)

    row = session.execute(
        text(
            """
            UPDATE environment_locks
            SET lease_until = :lease_until,
                updated_at = :now
            WHERE environment_id = :env_id
              AND owner_job_id = :job_id
              AND worker_id = :worker_id
              AND fence_epoch = :fence_epoch
              AND lease_until >= :now
            RETURNING environment_id
            """
        ),
        {
            "env_id": lock.environment_id,
            "job_id": lock.job_id,
            "worker_id": lock.worker_id,
            "fence_epoch": lock.fence_epoch,
            "lease_until": new_lease_until,
            "now": current_time,
        },
    ).first()
    session.commit()
    return row is not None


def release_environment_lock(
    session: Session,
    lock: AcquiredEnvironmentLock,
    *,
    now: datetime | None = None,
) -> bool:
    """Release lock only if this exact worker and fence_epoch still own it."""
    current_time = _resolve_now(now)
    row = session.execute(
        text(
            """
            UPDATE environment_locks
            SET owner_job_id = NULL,
                worker_id = NULL,
                lease_until = NULL,
                updated_at = :now
            WHERE environment_id = :env_id
              AND owner_job_id = :job_id
              AND worker_id = :worker_id
              AND fence_epoch = :fence_epoch
            RETURNING environment_id
            """
        ),
        {
            "env_id": lock.environment_id,
            "job_id": lock.job_id,
            "worker_id": lock.worker_id,
            "fence_epoch": lock.fence_epoch,
            "now": current_time,
        },
    ).first()
    session.commit()
    return row is not None


def check_environment_lock_still_owned(
    session: Session,
    lock: AcquiredEnvironmentLock,
    *,
    now: datetime | None = None,
) -> bool:
    current_time = _resolve_now(now)
    row = session.execute(
        text(
            """
            SELECT 1
            FROM environment_locks
            WHERE environment_id = :env_id
              AND owner_job_id = :job_id
              AND worker_id = :worker_id
              AND fence_epoch = :fence_epoch
              AND lease_until >= :now
            """
        ),
        {
            "env_id": lock.environment_id,
            "job_id": lock.job_id,
            "worker_id": lock.worker_id,
            "fence_epoch": lock.fence_epoch,
            "now": current_time,
        },
    ).first()
    return row is not None
