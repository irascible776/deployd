"""Centralized deployment/action enqueue logic shared by API, webhooks, and callbacks."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.secrets_cipher import decrypt_secret_value
from app.config import GhostShipSettings
from app.db.models import Deployment, Environment, EnvironmentVariable, Job, Project, Revision
from app.errors import PermanentDeploymentError
from app.jobs.job_queue import cancel_queued_jobs_for_older_generations, enqueue_job_idempotently
from app.logs.event_stream import record_deployment_event
from app.orchestrator.manifest_builder import (
    DesiredWorkloadSpec,
    validate_container_port,
    validate_http_path,
    validate_image_digest_reference,
)
from app.resources.capacity_admission import (
    ClusterCapacityBudget,
    EnvironmentResourceRequest,
    check_capacity_admission,
)


def validate_scaling_policy(
    *,
    scaling_mode: str,
    cpu_request_millicores: int,
    hpa_min_replicas: int,
    hpa_max_replicas: int,
    max_replicas_cap: int,
) -> None:
    """Enforce ADR 005: 'fixed' | 'hibernate' | 'hpa' are mutually exclusive."""
    if scaling_mode not in ("fixed", "hibernate", "hpa"):
        raise PermanentDeploymentError(
            "INVALID_SCALING_MODE",
            f"scaling_mode '{scaling_mode}' must be 'fixed', 'hibernate', or 'hpa'",
        )
    if scaling_mode == "hpa":
        if cpu_request_millicores <= 0:
            raise PermanentDeploymentError(
                "CPU_REQUEST_REQUIRED_FOR_HPA",
                "CPU request must be > 0 millicores when scaling_mode is 'hpa'",
            )
        if hpa_min_replicas < 1 or hpa_max_replicas < hpa_min_replicas:
            raise PermanentDeploymentError(
                "INVALID_HPA_BOUNDS",
                "HPA requires min_replicas >= 1 and max_replicas >= min_replicas",
            )
        if hpa_max_replicas > max_replicas_cap:
            raise PermanentDeploymentError(
                "HPA_MAX_EXCEEDS_CAP",
                f"HPA max_replicas ({hpa_max_replicas}) exceeds cap ({max_replicas_cap})",
            )


def load_active_env_vars_for_environment(
    session: Session,
    environment_id: uuid.UUID,
    settings: GhostShipSettings,
) -> tuple[dict[str, str], dict[str, str]]:
    """Return latest version of (config_env, decrypted_secret_env) for this environment."""
    rows = (
        session.execute(
            select(EnvironmentVariable)
            .where(EnvironmentVariable.environment_id == environment_id)
            .order_by(EnvironmentVariable.key.asc(), EnvironmentVariable.version.asc())
        )
        .scalars()
        .all()
    )

    config_env: dict[str, str] = {}
    secret_env: dict[str, str] = {}
    for row in rows:
        if row.kind == "config":
            config_env[row.key] = row.plain_value or ""
            secret_env.pop(row.key, None)
        elif row.kind == "secret" and row.encrypted_value:
            secret_env[row.key] = decrypt_secret_value(row.encrypted_value, settings)
            config_env.pop(row.key, None)
    return config_env, secret_env


def build_config_snapshot(
    session: Session,
    project: Project,
    env: Environment,
) -> dict[str, Any]:
    """Store non-secret config + secret version metadata so rollbacks are reproducible."""
    rows = (
        session.execute(
            select(EnvironmentVariable)
            .where(EnvironmentVariable.environment_id == env.id)
            .order_by(EnvironmentVariable.key.asc(), EnvironmentVariable.version.asc())
        )
        .scalars()
        .all()
    )
    secret_versions: dict[str, int] = {}
    config_values: dict[str, str] = {}
    for row in rows:
        if row.kind == "secret":
            secret_versions[row.key] = row.version
            config_values.pop(row.key, None)
        else:
            config_values[row.key] = row.plain_value or ""
            secret_versions.pop(row.key, None)

    return {
        "container_port": project.default_port,
        "ready_path": project.ready_path,
        "health_path": project.health_path,
        "cpu_request_millicores": env.cpu_request_millicores,
        "cpu_limit_millicores": env.cpu_limit_millicores,
        "memory_request_mib": env.memory_request_mib,
        "memory_limit_mib": env.memory_limit_mib,
        "replicas": env.desired_replicas,
        "scaling_mode": env.scaling_mode,
        "hpa_min_replicas": env.hpa_min_replicas,
        "hpa_max_replicas": env.hpa_max_replicas,
        "hpa_target_cpu_percent": env.hpa_target_cpu_percent,
        "config_env": config_values,
        "secret_versions": secret_versions,
    }


def build_workload_spec_from_revision(
    session: Session,
    project: Project,
    env: Environment,
    revision: Revision,
    generation: int,
    settings: GhostShipSettings,
    *,
    replicas_override: int | None = None,
) -> DesiredWorkloadSpec:
    snapshot = revision.config_snapshot or {}
    _, secret_env = load_active_env_vars_for_environment(session, env.id, settings)
    config_env = dict(snapshot.get("config_env", {}))
    desired_replicas = (
        replicas_override
        if replicas_override is not None
        else int(snapshot.get("replicas", env.desired_replicas))
    )
    if env.desired_state in ("stopped", "sleeping"):
        desired_replicas = 0

    return DesiredWorkloadSpec(
        project_id=str(project.id),
        environment_id=str(env.id),
        environment_kind=env.kind,
        namespace=env.namespace,
        hostname=env.hostname,
        revision_id=str(revision.id),
        generation=generation,
        image_ref=revision.image_ref,
        container_port=int(snapshot.get("container_port", project.default_port)),
        ready_path=str(snapshot.get("ready_path", project.ready_path)),
        health_path=str(snapshot.get("health_path", project.health_path)),
        cpu_request_millicores=int(
            snapshot.get("cpu_request_millicores", env.cpu_request_millicores)
        ),
        cpu_limit_millicores=int(snapshot.get("cpu_limit_millicores", env.cpu_limit_millicores)),
        memory_request_mib=int(snapshot.get("memory_request_mib", env.memory_request_mib)),
        memory_limit_mib=int(snapshot.get("memory_limit_mib", env.memory_limit_mib)),
        replicas=desired_replicas,
        scaling_mode=env.scaling_mode,
        hpa_min_replicas=env.hpa_min_replicas,
        hpa_max_replicas=env.hpa_max_replicas,
        hpa_target_cpu_percent=env.hpa_target_cpu_percent,
        ingress_class_name=settings.ingress_class_name,
        wake_gateway_service_name=settings.wake_gateway_service_name,
        wake_gateway_port=settings.wake_gateway_port,
        config_env=config_env,
        secret_env=secret_env,
        allow_surge=True,
    )


def check_environment_capacity_for_cluster(
    session: Session,
    env: Environment,
    settings: GhostShipSettings,
) -> None:
    """Reject deployments that exceed the configured cluster CPU/RAM budget (F2)."""
    other_envs = (
        session.execute(
            select(Environment).where(
                Environment.id != env.id,
                Environment.tombstone.is_(False),
                Environment.desired_state == "running",
            )
        )
        .scalars()
        .all()
    )
    other_cpu = sum(e.cpu_request_millicores * max(1, e.desired_replicas) for e in other_envs)
    other_mem = sum(e.memory_request_mib * max(1, e.desired_replicas) for e in other_envs)

    budget = ClusterCapacityBudget(
        total_cpu_millicores=settings.ghostship_cluster_cpu_millicores,
        total_memory_mib=settings.ghostship_cluster_memory_mib,
        platform_reserve_cpu_millicores=settings.ghostship_platform_reserve_cpu_millicores,
        platform_reserve_memory_mib=settings.ghostship_platform_reserve_memory_mib,
    )
    decision = check_capacity_admission(
        budget,
        other_reserved_cpu_millicores=other_cpu,
        other_reserved_memory_mib=other_mem,
        request=EnvironmentResourceRequest(
            cpu_request_millicores=env.cpu_request_millicores,
            cpu_limit_millicores=env.cpu_limit_millicores,
            memory_request_mib=env.memory_request_mib,
            memory_limit_mib=env.memory_limit_mib,
            replicas=max(1, env.desired_replicas),
            include_rolling_surge=True,
        ),
    )
    if not decision.admitted:
        raise PermanentDeploymentError("CAPACITY_EXCEEDED", decision.reason)


def enqueue_deployment_atomically(
    session: Session,
    *,
    project: Project,
    env: Environment,
    image_ref: str,
    settings: GhostShipSettings,
    cause: str,
    actor: str,
    idempotency_key: str,
    commit_sha: str | None = None,
    build_id: uuid.UUID | None = None,
    config_overrides: dict[str, Any] | None = None,
    target_revision: Revision | None = None,
) -> tuple[Deployment, Job, bool]:
    """Validate intent, check capacity, and persist Revision + Deployment + Job in one transaction."""
    existing_job = session.execute(
        select(Job).where(Job.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing_job is not None and existing_job.deployment_id is not None:
        existing_deployment = session.get(Deployment, existing_job.deployment_id)
        if existing_deployment is not None:
            return existing_deployment, existing_job, False

    if env.tombstone or env.desired_state == "deleted":
        raise PermanentDeploymentError(
            "ENVIRONMENT_DELETED",
            "Cannot deploy to a closed or deleted environment",
        )

    validated_image = validate_image_digest_reference(image_ref, settings.allowed_registry_prefixes)
    if not validated_image.startswith(project.allowed_image_prefix):
        raise PermanentDeploymentError(
            "IMAGE_PREFIX_MISMATCH",
            f"Image must start with project allowlisted prefix '{project.allowed_image_prefix}'",
        )
    validate_container_port(project.default_port)
    validate_http_path(project.ready_path, "ready_path")
    validate_http_path(project.health_path, "health_path")
    validate_scaling_policy(
        scaling_mode=env.scaling_mode,
        cpu_request_millicores=env.cpu_request_millicores,
        hpa_min_replicas=env.hpa_min_replicas,
        hpa_max_replicas=env.hpa_max_replicas,
        max_replicas_cap=settings.max_replicas_cap,
    )
    check_environment_capacity_for_cluster(session, env, settings)

    # Bump desired generation and supersede older queued work atomically.
    env.desired_generation += 1
    new_generation = env.desired_generation
    env.desired_state = "running"
    env.observed_status = "updating"
    if commit_sha:
        env.desired_sha = commit_sha

    if target_revision is not None:
        revision = target_revision
    else:
        snapshot = build_config_snapshot(session, project, env)
        if config_overrides:
            snapshot["config_env"] = {**snapshot.get("config_env", {}), **config_overrides}
        revision = Revision(
            environment_id=env.id,
            build_id=build_id,
            image_ref=validated_image,
            commit_sha=commit_sha,
            config_snapshot=snapshot,
        )
        session.add(revision)
        session.flush()

    previous_revision_id = env.active_revision_id
    env.desired_revision_id = revision.id

    deployment = Deployment(
        environment_id=env.id,
        revision_id=revision.id,
        previous_revision_id=previous_revision_id,
        generation=new_generation,
        status="queued",
        cause=cause,
        actor=actor,
    )
    session.add(deployment)
    session.flush()

    cancel_queued_jobs_for_older_generations(
        session,
        environment_id=env.id,
        min_keep_generation=new_generation,
        reason=f"Superseded by generation {new_generation} ({cause})",
    )

    job, created = enqueue_job_idempotently(
        session,
        environment_id=env.id,
        deployment_id=deployment.id,
        job_type="deploy",
        generation=new_generation,
        priority=20 if cause == "manual_rollback" else 10,
        max_attempts=settings.job_max_attempts,
        idempotency_key=idempotency_key,
        payload={"revision_id": str(revision.id), "cause": cause},
    )
    record_deployment_event(
        session,
        environment_id=env.id,
        deployment_id=deployment.id,
        event_type="deployment_queued",
        message=f"Queued {cause} for generation {new_generation}",
        detail={"image_ref": validated_image, "job_id": str(job.id), "commit_sha": commit_sha},
    )
    session.commit()
    session.refresh(deployment)
    session.refresh(job)
    return deployment, job, created


def count_active_preview_environments(session: Session, project_id: uuid.UUID) -> int:
    count = session.execute(
        select(func.count(Environment.id)).where(
            Environment.project_id == project_id,
            Environment.kind == "preview",
            Environment.tombstone.is_(False),
            Environment.desired_state != "deleted",
        )
    ).scalar_one()
    return int(count or 0)
