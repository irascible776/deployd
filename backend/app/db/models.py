"""Relational schema for GhostShip control plane, queue, locks, history, and audits."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("owner_id", "slug", name="uq_projects_owner_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(63), nullable=False)
    repo_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    repo_full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    production_branch: Mapped[str] = mapped_column(String(128), nullable=False, default="main")
    dockerfile_path: Mapped[str] = mapped_column(
        String(255), nullable=False, default="./Dockerfile"
    )
    build_context: Mapped[str] = mapped_column(String(255), nullable=False, default=".")
    allowed_workflow_path: Mapped[str] = mapped_column(
        String(255), nullable=False, default=".github/workflows/ghostship.yml"
    )
    allowed_image_prefix: Mapped[str] = mapped_column(String(255), nullable=False)
    public_build_args: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    rollout_timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_port: Mapped[int] = mapped_column(Integer, nullable=False, default=8000)
    ready_path: Mapped[str] = mapped_column(String(255), nullable=False, default="/readyz")
    health_path: Mapped[str] = mapped_column(String(255), nullable=False, default="/healthz")
    auto_deploy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    pr_previews_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    callback_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Environment(Base):
    __tablename__ = "environments"
    __table_args__ = (
        UniqueConstraint("project_id", "kind", "external_key", name="uq_env_project_kind_key"),
        CheckConstraint("kind IN ('production', 'preview')", name="ck_env_kind"),
        CheckConstraint(
            "desired_state IN ('running', 'stopped', 'sleeping', 'deleted')",
            name="ck_env_desired_state",
        ),
        CheckConstraint(
            "scaling_mode IN ('fixed', 'hibernate', 'hpa')",
            name="ck_env_scaling_mode",
        ),
        CheckConstraint("desired_replicas >= 0", name="ck_env_desired_replicas_nonneg"),
        CheckConstraint(
            "hpa_min_replicas >= 1 AND hpa_max_replicas >= hpa_min_replicas",
            name="ck_env_hpa_bounds",
        ),
        Index("ix_environments_project_status", "project_id", "observed_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="production")
    external_key: Mapped[str] = mapped_column(String(64), nullable=False, default="main")
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    namespace: Mapped[str] = mapped_column(String(63), unique=True, nullable=False)
    hostname: Mapped[str] = mapped_column(String(253), unique=True, nullable=False)
    allowed_caller_environment_ids: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )

    desired_state: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    desired_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    desired_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    active_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    desired_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    observed_generation: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    observed_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    observation_stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_observed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Closure tombstone prevents late builds from resurrecting closed previews (M8).
    tombstone: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    auto_repair_drift: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    drift_summary: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)

    # Resource policy (F2)
    cpu_request_millicores: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    cpu_limit_millicores: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    memory_request_mib: Mapped[int] = mapped_column(Integer, nullable=False, default=64)
    memory_limit_mib: Mapped[int] = mapped_column(Integer, nullable=False, default=256)
    desired_replicas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # Scaling policy: mutually exclusive 'fixed' | 'hibernate' | 'hpa' (ADR 005)
    scaling_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="fixed")
    hpa_min_replicas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    hpa_max_replicas: Mapped[int] = mapped_column(Integer, nullable=False, default=4)
    hpa_target_cpu_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=60)

    # Ghost Mode hibernation & single-flight wake tracking (F5 / M9)
    idle_threshold_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=1800)
    wake_epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    in_flight_requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class EnvironmentLock(Base):
    """Per-environment lease row with a monotonically increasing fencing epoch (ADR 002)."""

    __tablename__ = "environment_locks"

    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), primary_key=True
    )
    owner_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fence_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Build(Base):
    __tablename__ = "builds"
    __table_args__ = (
        UniqueConstraint(
            "repo_id", "workflow_run_id", "run_attempt", name="uq_builds_repo_run_attempt"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    repo_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    workflow_run_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    run_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    workflow_path: Mapped[str] = mapped_column(String(255), nullable=False)
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_verification")
    run_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Revision(Base):
    """Immutable release artifact: exact image digest + runtime config snapshot."""

    __tablename__ = "revisions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    build_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("builds.id", ondelete="SET NULL"), nullable=True
    )
    image_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    known_good: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Deployment(Base):
    __tablename__ = "deployments"
    __table_args__ = (Index("ix_deployments_env_created", "environment_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    revision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("revisions.id", ondelete="RESTRICT"), nullable=False
    )
    previous_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("revisions.id", ondelete="SET NULL"), nullable=True
    )
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    cause: Mapped[str] = mapped_column(String(64), nullable=False, default="manual_deploy")
    actor: Mapped[str] = mapped_column(String(255), nullable=False, default="operator")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rollback_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index(
            "ix_jobs_ready_queue",
            "state",
            "available_at",
            "priority",
            "created_at",
        ),
        Index(
            "uq_jobs_active_wake_epoch",
            "environment_id",
            "wake_epoch",
            unique=True,
            postgresql_where=text("job_type = 'wake' AND wake_epoch IS NOT NULL"),
        ),
        CheckConstraint(
            "state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled', 'dead_letter')",
            name="ck_jobs_state",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("deployments.id", ondelete="SET NULL"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(String(32), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    wake_epoch: Mapped[int | None] = mapped_column(Integer, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_epoch: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    idempotency_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class DeploymentEvent(Base):
    __tablename__ = "deployment_events"
    __table_args__ = (
        UniqueConstraint("deployment_id", "seq", name="uq_deployment_events_dep_seq"),
        Index("ix_deployment_events_env_id", "environment_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    deployment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("deployments.id", ondelete="CASCADE"), nullable=True
    )
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Domain(Base):
    __tablename__ = "domains"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    hostname: Mapped[str] = mapped_column(String(253), unique=True, nullable=False)
    routing_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    tls_secret_name: Mapped[str | None] = mapped_column(String(253), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class EnvironmentVariable(Base):
    __tablename__ = "environment_variables"
    __table_args__ = (
        UniqueConstraint("environment_id", "key", "version", name="uq_env_var_key_version"),
        CheckConstraint("kind IN ('config', 'secret', 'deleted')", name="ck_env_var_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    environment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("environments.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="config")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    plain_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=new_uuid)
    delivery_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    repo_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="received")
    outcome: Mapped[str] = mapped_column(Text, nullable=False, default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
