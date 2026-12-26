"""GhostShip FastAPI control plane API entrypoint."""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.auth_service import (
    create_signed_session_token,
    get_current_operator,
    seed_default_operator_user,
    verify_password,
)
from app.auth.env_import import parse_env_file
from app.auth.secrets_cipher import encrypt_secret_value
from app.config import get_settings
from app.db.database import check_database_readiness, get_db_session, get_session_factory
from app.db.models import (
    AuditLog,
    Build,
    Deployment,
    DeploymentEvent,
    Environment,
    EnvironmentVariable,
    Job,
    Project,
    Revision,
    User,
)
from app.deployments.deployment_service import (
    enqueue_deployment_atomically,
    latest_variables,
    pending_variable_keys,
    validate_scaling_policy,
)
from app.errors import GhostShipError
from app.hibernation.wake_coordinator import request_single_flight_environment_wake
from app.integrations.github.build_callback_handler import process_verified_build_callback
from app.integrations.github.github_api_client import GitHubApiClient
from app.integrations.github.webhook_handler import process_github_webhook_event
from app.jobs.job_queue import (
    cancel_queued_jobs_for_older_generations,
    enqueue_job_idempotently,
    retry_dead_letter_job,
)
from app.logging_config import configure_structured_logging, redact_sensitive_mapping
from app.logs.event_stream import (
    parse_last_event_id,
    record_deployment_event,
    stream_deployment_events_sse,
)
from app.logs.pod_log_stream import stream_bounded_pod_logs_sse
from app.monitoring.metrics_registry import (
    JOBS_QUEUED,
    JOBS_RUNNING,
    render_prometheus_metrics,
)
from app.monitoring.prometheus_client import (
    fetch_environment_memory_history,
    fetch_environment_metrics_summary,
)
from app.orchestrator.kubernetes_client import KubernetesClientAdapter
from app.orchestrator.manifest_builder import (
    build_deterministic_hostname,
    build_deterministic_namespace_name,
    validate_container_port,
    validate_env_key,
    validate_http_path,
    validate_project_slug,
)

logger = logging.getLogger(__name__)


# --- Pydantic request schemas ---


class LoginRequest(BaseModel):
    email: str
    password: str


class CreateProjectRequest(BaseModel):
    slug: str = Field(..., min_length=1, max_length=32)
    allowed_image_prefix: str = Field(..., min_length=1, max_length=255)
    repo_id: int | None = None
    repo_full_name: str | None = None
    production_branch: str = "main"
    dockerfile_path: str = "./Dockerfile"
    build_context: str = "."
    allowed_workflow_path: str = ".github/workflows/ghostship.yml"
    default_port: int = 8000
    ready_path: str = "/readyz"
    health_path: str = "/healthz"
    auto_deploy: bool = True
    pr_previews_enabled: bool = False


class UpdateProjectRequest(BaseModel):
    public_build_args: dict[str, str] | None = None
    rollout_timeout_seconds: int | None = Field(default=None, ge=10)
    allowed_image_prefix: str | None = Field(default=None, max_length=255)
    dockerfile_path: str | None = Field(default=None, max_length=255)
    build_context: str | None = Field(default=None, max_length=255)
    production_branch: str | None = Field(default=None, max_length=128)
    default_port: int | None = None
    ready_path: str | None = None
    health_path: str | None = None
    auto_deploy: bool | None = None
    pr_previews_enabled: bool | None = None


class UpdateNetworkLinksRequest(BaseModel):
    allowed_caller_environment_ids: list[uuid.UUID]


class DeployRequest(BaseModel):
    image_ref: str
    idempotency_key: str | None = None
    commit_sha: str | None = None
    config_overrides: dict[str, str] | None = None


class RollbackRequest(BaseModel):
    revision_id: uuid.UUID
    idempotency_key: str | None = None


class UpdateResourcesRequest(BaseModel):
    cpu_request_millicores: int | None = None
    cpu_limit_millicores: int | None = None
    memory_request_mib: int | None = None
    memory_limit_mib: int | None = None
    desired_replicas: int | None = None
    scaling_mode: str | None = None
    hpa_min_replicas: int | None = None
    hpa_max_replicas: int | None = None
    hpa_target_cpu_percent: int | None = None
    idle_threshold_seconds: int | None = None
    auto_repair_drift: bool | None = None


class UpsertEnvVarRequest(BaseModel):
    key: str
    value: str
    kind: str = Field(default="config", pattern="^(config|secret)$")


class ActivityUpdateRequest(BaseModel):
    in_flight_delta: int = 0
    touch_activity: bool = True


# --- Helpers ---


def _record_audit_log(
    session: Session,
    *,
    actor: str,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=redact_sensitive_mapping(detail or {}),
        )
    )


def _get_owned_project(session: Session, project_id: uuid.UUID, owner: User) -> Project:
    project = session.get(Project, project_id)
    if project is None or project.owner_id != owner.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


def _get_owned_environment(
    session: Session, environment_id: uuid.UUID, owner: User
) -> tuple[Environment, Project]:
    env = session.get(Environment, environment_id)
    if env is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Environment not found")
    project = _get_owned_project(session, env.project_id, owner)
    return env, project


def _serialize_project(project: Project) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "owner_id": str(project.owner_id),
        "slug": project.slug,
        "repo_id": project.repo_id,
        "repo_full_name": project.repo_full_name,
        "production_branch": project.production_branch,
        "public_build_args": project.public_build_args or {},
        "rollout_timeout_seconds": project.rollout_timeout_seconds or get_settings().rollout_timeout_seconds,
        "dockerfile_path": project.dockerfile_path,
        "build_context": project.build_context,
        "allowed_workflow_path": project.allowed_workflow_path,
        "allowed_image_prefix": project.allowed_image_prefix,
        "default_port": project.default_port,
        "ready_path": project.ready_path,
        "health_path": project.health_path,
        "auto_deploy": project.auto_deploy,
        "pr_previews_enabled": project.pr_previews_enabled,
        "created_at": project.created_at.isoformat() if project.created_at else None,
    }


def _serialize_environment(env: Environment, public_port: int) -> dict[str, Any]:
    port_suffix = "" if public_port in (80, 443) else f":{public_port}"
    return {
        "id": str(env.id),
        "project_id": str(env.project_id),
        "kind": env.kind,
        "external_key": env.external_key,
        "pr_number": env.pr_number,
        "namespace": env.namespace,
        "hostname": env.hostname,
        "url": f"http://{env.hostname}{port_suffix}",
        "internal_url": f"http://app.{env.namespace}.svc.cluster.local.:80",
        "allowed_caller_environment_ids": env.allowed_caller_environment_ids,
        "desired_state": env.desired_state,
        "desired_sha": env.desired_sha,
        "desired_revision_id": str(env.desired_revision_id) if env.desired_revision_id else None,
        "active_revision_id": str(env.active_revision_id) if env.active_revision_id else None,
        "desired_generation": env.desired_generation,
        "observed_generation": env.observed_generation,
        "observed_status": env.observed_status,
        "observation_stale": env.observation_stale,
        "last_observed_at": env.last_observed_at.isoformat() if env.last_observed_at else None,
        "tombstone": env.tombstone,
        "auto_repair_drift": env.auto_repair_drift,
        "drift_summary": env.drift_summary,
        "cpu_request_millicores": env.cpu_request_millicores,
        "cpu_limit_millicores": env.cpu_limit_millicores,
        "memory_request_mib": env.memory_request_mib,
        "memory_limit_mib": env.memory_limit_mib,
        "desired_replicas": env.desired_replicas,
        "scaling_mode": env.scaling_mode,
        "hpa_min_replicas": env.hpa_min_replicas,
        "hpa_max_replicas": env.hpa_max_replicas,
        "hpa_target_cpu_percent": env.hpa_target_cpu_percent,
        "idle_threshold_seconds": env.idle_threshold_seconds,
        "wake_epoch": env.wake_epoch,
        "in_flight_requests": env.in_flight_requests,
        "last_activity_at": env.last_activity_at.isoformat() if env.last_activity_at else None,
    }


def _serialize_deployment(dep: Deployment) -> dict[str, Any]:
    return {
        "id": str(dep.id),
        "environment_id": str(dep.environment_id),
        "revision_id": str(dep.revision_id),
        "previous_revision_id": str(dep.previous_revision_id) if dep.previous_revision_id else None,
        "generation": dep.generation,
        "status": dep.status,
        "cause": dep.cause,
        "actor": dep.actor,
        "error_code": dep.error_code,
        "error_reason": dep.error_reason,
        "rollback_status": dep.rollback_status,
        "started_at": dep.started_at.isoformat() if dep.started_at else None,
        "finished_at": dep.finished_at.isoformat() if dep.finished_at else None,
        "created_at": dep.created_at.isoformat() if dep.created_at else None,
    }


# --- FastAPI app setup ---


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_structured_logging(settings.log_level)
    try:
        with get_session_factory()() as session:
            seed_default_operator_user(session, settings)
    except Exception as error:
        logger.warning(
            "Skipping startup operator seed (DB may not be migrated yet)",
            extra={"detail": {"error": str(error)}},
        )
    yield


app = FastAPI(title="GhostShip Control Plane", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def attach_request_id(request: Request, call_next: Any) -> Response:
    settings = get_settings()
    origin = request.headers.get("origin")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin:
        scheme = "https" if settings.session_cookie_secure else request.url.scheme
        if origin != f"{scheme}://{request.headers.get('host')}":
            return JSONResponse(status_code=403, content={"detail": "Cross-origin write denied"})
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def handle_invalid_request(_request: Request, error: RequestValidationError) -> JSONResponse:
    # FastAPI's default body validation response can echo sensitive input.
    field = error.errors()[0]["loc"][:2]
    name = field[1] if len(field) > 1 and isinstance(field[1], str) else "request"
    return JSONResponse(status_code=422, content={"detail": f"Invalid {name}. Check the field format."})


@app.exception_handler(GhostShipError)
async def handle_ghostship_error(_request: Request, error: GhostShipError) -> JSONResponse:
    status_code = status.HTTP_400_BAD_REQUEST
    if error.code in ("INVALID_WEBHOOK_SIGNATURE", "INVALID_CALLBACK_TOKEN"):
        status_code = status.HTTP_401_UNAUTHORIZED
    elif error.code in (
        "FORK_PR_REJECTED",
        "UNKNOWN_REPOSITORY",
        "DISALLOWED_WORKFLOW",
        "DISALLOWED_REF",
    ):
        status_code = status.HTTP_403_FORBIDDEN
    elif error.code in ("CAPACITY_EXCEEDED", "PREVIEW_CAP_REACHED", "ENVIRONMENT_DELETED"):
        status_code = status.HTTP_409_CONFLICT
    return JSONResponse(
        status_code=status_code,
        content={"error_code": error.code, "detail": error.message, "retryable": error.retryable},
    )


# --- Operational endpoints ---


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/readyz")
def readyz(db_session: Session = Depends(get_db_session)) -> dict[str, str]:
    if not check_database_readiness(db_session):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="DB not ready")
    return {"status": "ready"}


@app.get("/metrics")
def metrics(db_session: Session = Depends(get_db_session)) -> Response:
    # Keep queue gauges fresh on every Prometheus scrape even if no worker loop just ticked.
    try:
        JOBS_QUEUED.clear()
        queued_rows = db_session.execute(
            select(Job.job_type, func.count(Job.id))
            .where(Job.state == "queued")
            .group_by(Job.job_type)
        ).all()
        for job_type, count in queued_rows:
            JOBS_QUEUED.labels(job_type=job_type).set(int(count))
        running_count = db_session.execute(
            select(func.count(Job.id)).where(Job.state == "running")
        ).scalar_one()
        JOBS_RUNNING.set(int(running_count or 0))
    except Exception as error:
        logger.warning(
            "Unable to refresh queue depth gauges during /metrics scrape",
            extra={"detail": {"error": str(error)}},
        )
    content, media_type = render_prometheus_metrics()
    return Response(content=content, media_type=media_type)


# --- Auth endpoints ---


@app.post("/api/v1/auth/login")
def login(
    body: LoginRequest,
    response: Response,
    db_session: Session = Depends(get_db_session),
) -> dict[str, str]:
    settings = get_settings()
    user = db_session.execute(
        select(User).where(User.email == body.email.strip().lower())
    ).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = create_signed_session_token(user.id, user.email, settings)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
        max_age=settings.session_ttl_seconds,
    )
    return {"email": user.email, "role": user.role}


@app.post("/api/v1/auth/logout")
def logout(response: Response) -> dict[str, str]:
    settings = get_settings()
    response.delete_cookie(settings.session_cookie_name, secure=settings.session_cookie_secure, httponly=True)
    return {"status": "logged_out"}


@app.get("/api/v1/auth/me")
def me(user: User = Depends(get_current_operator)) -> dict[str, str]:
    return {"id": str(user.id), "email": user.email, "role": user.role}


# --- Project endpoints ---


@app.get("/api/v1/dashboard")
def dashboard_summary(
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    reserved_cpu = reserved_memory = 0
    for env in db_session.scalars(select(Environment).where(
        Environment.tombstone.is_(False), Environment.desired_state == "running"
    )):
        reserved_cpu += env.cpu_request_millicores * max(1, env.desired_replicas)
        reserved_memory += env.memory_request_mib * max(1, env.desired_replicas)
    recent = db_session.execute(
        select(Deployment, Project.slug)
        .join(Environment, Deployment.environment_id == Environment.id)
        .join(Project, Environment.project_id == Project.id)
        .where(Project.owner_id == user.id, Environment.tombstone.is_(False))
        .order_by(Deployment.created_at.desc()).limit(5)
    )
    return {
        "cpu": max(0, settings.ghostship_cluster_cpu_millicores
                   - settings.ghostship_platform_reserve_cpu_millicores - reserved_cpu),
        "memory": max(0, settings.ghostship_cluster_memory_mib
                      - settings.ghostship_platform_reserve_memory_mib - reserved_memory),
        "recent": [dict(_serialize_deployment(dep), project=slug) for dep, slug in recent],
    }


@app.get("/api/v1/projects")
def list_projects(
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> list[dict[str, Any]]:
    projects = (
        db_session.execute(
            select(Project).where(Project.owner_id == user.id).order_by(Project.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_project(project) for project in projects]


@app.post("/api/v1/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    body: CreateProjectRequest,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    slug = validate_project_slug(body.slug)
    validate_container_port(body.default_port)
    validate_http_path(body.ready_path, "ready_path")
    validate_http_path(body.health_path, "health_path")

    existing = db_session.execute(
        select(Project).where(Project.owner_id == user.id, Project.slug == slug)
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Project '{slug}' already exists",
        )

    project = Project(
        owner_id=user.id,
        slug=slug,
        repo_id=body.repo_id,
        repo_full_name=body.repo_full_name,
        production_branch=body.production_branch.strip(),
        dockerfile_path=body.dockerfile_path.strip(),
        build_context=body.build_context.strip(),
        allowed_workflow_path=body.allowed_workflow_path.strip(),
        allowed_image_prefix=body.allowed_image_prefix.strip(),
        default_port=body.default_port,
        ready_path=body.ready_path.strip(),
        health_path=body.health_path.strip(),
        auto_deploy=body.auto_deploy,
        pr_previews_enabled=body.pr_previews_enabled,
    )
    db_session.add(project)
    db_session.flush()

    env_id = uuid.uuid4()
    prod_env = Environment(
        id=env_id,
        project_id=project.id,
        kind="production",
        external_key=project.production_branch,
        namespace=build_deterministic_namespace_name(slug, str(env_id), "production"),
        hostname=build_deterministic_hostname(slug, settings.ghostship_base_domain, "production"),
        desired_state="running",
        observed_status="pending",
        cpu_request_millicores=settings.default_cpu_request_millicores,
        cpu_limit_millicores=settings.default_cpu_limit_millicores,
        memory_request_mib=settings.default_memory_request_mib,
        memory_limit_mib=settings.default_memory_limit_mib,
        idle_threshold_seconds=settings.idle_hibernate_threshold_seconds,
    )
    db_session.add(prod_env)
    _record_audit_log(
        db_session,
        actor=user.email,
        action="project_created",
        target_type="project",
        target_id=str(project.id),
        detail={"slug": slug},
    )
    db_session.commit()
    db_session.refresh(project)
    db_session.refresh(prod_env)
    result = _serialize_project(project)
    result["production_environment"] = _serialize_environment(
        prod_env, settings.ghostship_public_port
    )
    return result


@app.get("/api/v1/projects/{project_id}")
def get_project(
    project_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    return _serialize_project(_get_owned_project(db_session, project_id, user))


@app.patch("/api/v1/projects/{project_id}")
def update_project(
    project_id: uuid.UUID,
    body: UpdateProjectRequest,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    project = _get_owned_project(db_session, project_id, user)
    settings = get_settings()
    if body.public_build_args is not None:
        args = body.public_build_args
        if len(args) > settings.env_import_max_keys:
            raise HTTPException(400, "Too many public arguments.")
        for key, value in args.items():
            if (not key.startswith("NEXT_PUBLIC_") or validate_env_key(key) != key
                    or any(c in value for c in ("\n", "\r", "\0"))):
                raise HTTPException(400, "Use a public NEXT_PUBLIC_ name and single-line value.")
        if sum(len(k.encode()) + len(v.encode()) for k, v in args.items()) > settings.env_import_max_bytes:
            raise HTTPException(413, "Public build arguments are too large.")
        project.public_build_args = args
    if body.rollout_timeout_seconds is not None:
        if body.rollout_timeout_seconds > settings.rollout_timeout_max_seconds:
            raise HTTPException(400, "Rollout timeout exceeds the configured maximum.")
        project.rollout_timeout_seconds = body.rollout_timeout_seconds
    for field in ("build_context", "dockerfile_path", "production_branch", "allowed_image_prefix"):
        value = getattr(body, field)
        if value is None:
            continue
        value = value.strip()
        if not value or value.startswith("/") or ".." in value.split("/") or any(
            c in value for c in ("\n", "\r", "\0", "\\")
        ):
            raise HTTPException(400, f"Invalid {field}. Use a nonempty relative path or name.")
        if field == "production_branch" and value != project.production_branch:
            production = db_session.scalar(select(Environment).where(
                Environment.project_id == project.id, Environment.kind == "production"
            ).with_for_update())
            if production:
                production.external_key = value
                production.desired_sha = None
        setattr(project, field, value)
    if body.default_port is not None:
        project.default_port = validate_container_port(body.default_port)
    if body.ready_path is not None:
        project.ready_path = validate_http_path(body.ready_path, "ready_path")
    if body.health_path is not None:
        project.health_path = validate_http_path(body.health_path, "health_path")
    if body.auto_deploy is not None:
        project.auto_deploy = body.auto_deploy
    if body.pr_previews_enabled is not None:
        project.pr_previews_enabled = body.pr_previews_enabled
    db_session.commit()
    db_session.refresh(project)
    return _serialize_project(project)


@app.delete("/api/v1/projects/{project_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_project(
    project_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    project = _get_owned_project(db_session, project_id, user)
    envs = (
        db_session.execute(select(Environment).where(Environment.project_id == project.id))
        .scalars()
        .all()
    )
    job_ids: list[str] = []
    for env in envs:
        env.tombstone = True
        env.desired_state = "deleted"
        env.observed_status = "deleting"
        env.desired_generation += 1
        cancel_queued_jobs_for_older_generations(
            db_session,
            environment_id=env.id,
            min_keep_generation=env.desired_generation,
            reason="Project deletion requested",
        )
        job, _ = enqueue_job_idempotently(
            db_session,
            environment_id=env.id,
            job_type="delete",
            generation=env.desired_generation,
            priority=30,
            max_attempts=settings.job_max_attempts,
            idempotency_key=f"project-delete:{env.id}:g{env.desired_generation}",
        )
        job_ids.append(str(job.id))
    _record_audit_log(
        db_session,
        actor=user.email,
        action="project_delete_requested",
        target_type="project",
        target_id=str(project.id),
        detail={"env_count": len(envs)},
    )
    db_session.commit()
    return {"status": "deleting", "project_id": str(project.id), "delete_job_ids": job_ids}


# --- Environment endpoints ---


@app.get("/api/v1/projects/{project_id}/builds")
def list_project_builds(
    project_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> list[dict[str, Any]]:
    project = _get_owned_project(db_session, project_id, user)
    builds = (
        db_session.execute(
            select(Build)
            .where(Build.project_id == project.id)
            .order_by(Build.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(b.id),
            "workflow_run_id": b.workflow_run_id,
            "run_attempt": b.run_attempt,
            "workflow_path": b.workflow_path,
            "source_ref": b.source_ref,
            "commit_sha": b.commit_sha,
            "pr_number": b.pr_number,
            "image_ref": b.image_ref,
            "status": b.status,
            "run_url": b.run_url,
            "created_at": b.created_at.isoformat() if b.created_at else None,
        }
        for b in builds
    ]


@app.get("/api/v1/projects/{project_id}/environments")
def list_project_environments(
    project_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> list[dict[str, Any]]:
    settings = get_settings()
    project = _get_owned_project(db_session, project_id, user)
    envs = (
        db_session.execute(
            select(Environment)
            .where(Environment.project_id == project.id)
            .order_by(Environment.kind.asc(), Environment.created_at.asc())
        )
        .scalars()
        .all()
    )
    return [_serialize_environment(env, settings.ghostship_public_port) for env in envs]


@app.get("/api/v1/environments/{environment_id}")
def get_environment(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    result = _serialize_environment(env, settings.ghostship_public_port)
    result["pending_variables"] = pending_variable_keys(db_session, env)
    return result


@app.put("/api/v1/environments/{environment_id}/network")
def update_environment_network(
    environment_id: uuid.UUID,
    body: UpdateNetworkLinksRequest,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Persist caller permissions and apply them through the deployment queue."""
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    if env.kind != "production" or env.tombstone or env.desired_state == "deleted":
        raise HTTPException(status_code=400, detail="Private links require a production environment")

    caller_ids = body.allowed_caller_environment_ids
    if len(caller_ids) > settings.network_max_callers or len(set(caller_ids)) != len(caller_ids):
        raise HTTPException(status_code=400, detail="Too many or duplicate caller environments")
    for caller_id in caller_ids:
        if caller_id == env.id:
            raise HTTPException(status_code=400, detail="An environment cannot link to itself")
        caller, _ = _get_owned_environment(db_session, caller_id, user)
        if caller.kind != "production" or caller.tombstone:
            raise HTTPException(status_code=400, detail="Caller must be an active production environment")

    normalized = sorted(str(caller_id) for caller_id in caller_ids)
    if normalized == sorted(env.allowed_caller_environment_ids):
        return {"status": "unchanged", "environment": _serialize_environment(env, settings.ghostship_public_port)}

    env.allowed_caller_environment_ids = normalized
    job_id: str | None = None
    if env.desired_revision_id or env.active_revision_id:
        job, _ = enqueue_job_idempotently(
            db_session,
            environment_id=env.id,
            job_type="network",
            generation=env.desired_generation,
            priority=20,
            max_attempts=settings.job_max_attempts,
            idempotency_key=f"network:{env.id}:{uuid.uuid4()}",
        )
        job_id = str(job.id)
    record_deployment_event(
        db_session,
        environment_id=env.id,
        event_type="network_links_updated",
        message=f"Allowed callers changed to {len(normalized)} production environment(s)",
    )
    db_session.commit()
    db_session.refresh(env)
    return {
        "status": "queued" if job_id else "saved",
        "job_id": job_id,
        "environment": _serialize_environment(env, settings.ghostship_public_port),
    }


@app.post("/api/v1/environments/{environment_id}/deploy", status_code=status.HTTP_202_ACCEPTED)
def deploy_environment(
    environment_id: uuid.UUID,
    body: DeployRequest,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, project = _get_owned_environment(db_session, environment_id, user)
    idem_key = body.idempotency_key or f"manual-deploy:{env.id}:{uuid.uuid4()}"
    deployment, job, created = enqueue_deployment_atomically(
        db_session,
        project=project,
        env=env,
        image_ref=body.image_ref,
        settings=settings,
        cause="manual_deploy",
        actor=user.email,
        idempotency_key=idem_key,
        commit_sha=body.commit_sha,
        config_overrides=body.config_overrides,
    )
    return {
        "status": "queued" if created else "duplicate",
        "deployment_id": str(deployment.id),
        "job_id": str(job.id),
        "generation": deployment.generation,
    }


@app.post("/api/v1/environments/{environment_id}/rollback", status_code=status.HTTP_202_ACCEPTED)
def rollback_environment(
    environment_id: uuid.UUID,
    body: RollbackRequest,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, project = _get_owned_environment(db_session, environment_id, user)
    target_rev = db_session.get(Revision, body.revision_id)
    if target_rev is None or target_rev.environment_id != env.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Revision not found")

    if not target_rev.known_good:
        raise HTTPException(status_code=409, detail="Rollback requires a verified revision")

    idem_key = body.idempotency_key or f"manual-rollback:{env.id}:{uuid.uuid4()}"
    deployment, job, created = enqueue_deployment_atomically(
        db_session,
        project=project,
        env=env,
        image_ref=target_rev.image_ref,
        settings=settings,
        cause="manual_rollback",
        actor=user.email,
        idempotency_key=idem_key,
        commit_sha=target_rev.commit_sha,
        target_revision=target_rev,
    )
    return {
        "status": "queued" if created else "duplicate",
        "deployment_id": str(deployment.id),
        "job_id": str(job.id),
        "generation": deployment.generation,
    }


@app.post("/api/v1/environments/{environment_id}/restart", status_code=status.HTTP_202_ACCEPTED)
def restart_environment(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, project = _get_owned_environment(db_session, environment_id, user)
    rev_id = env.active_revision_id or env.desired_revision_id
    rev = db_session.get(Revision, rev_id) if rev_id else None
    if rev is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No deployed revision available to restart",
        )
    deployment, job, _ = enqueue_deployment_atomically(
        db_session,
        project=project,
        env=env,
        image_ref=rev.image_ref,
        settings=settings,
        cause="manual_restart",
        actor=user.email,
        idempotency_key=f"manual-restart:{env.id}:{uuid.uuid4()}",
        commit_sha=rev.commit_sha,
        target_revision=rev,
    )
    return {
        "status": "queued",
        "deployment_id": str(deployment.id),
        "job_id": str(job.id),
        "generation": deployment.generation,
    }


@app.post("/api/v1/environments/{environment_id}/stop", status_code=status.HTTP_202_ACCEPTED)
def stop_environment(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    env.desired_state = "stopped"
    env.desired_generation += 1
    job, _ = enqueue_job_idempotently(
        db_session,
        environment_id=env.id,
        job_type="stop",
        generation=env.desired_generation,
        priority=30,
        max_attempts=settings.job_max_attempts,
        idempotency_key=f"stop:{env.id}:g{env.desired_generation}",
    )
    record_deployment_event(
        db_session,
        environment_id=env.id,
        event_type="stop_requested",
        message="Explicit stop requested by operator",
    )
    db_session.commit()
    return {"status": "queued", "job_id": str(job.id), "generation": env.desired_generation}


@app.post("/api/v1/environments/{environment_id}/start", status_code=status.HTTP_202_ACCEPTED)
def start_environment(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    env.desired_state = "running"
    env.observed_status = "updating"
    env.desired_generation += 1
    job, _ = enqueue_job_idempotently(
        db_session,
        environment_id=env.id,
        job_type="start",
        generation=env.desired_generation,
        priority=25,
        max_attempts=settings.job_max_attempts,
        idempotency_key=f"start:{env.id}:g{env.desired_generation}",
    )
    record_deployment_event(
        db_session,
        environment_id=env.id,
        event_type="start_requested",
        message="Explicit start requested by operator",
    )
    db_session.commit()
    return {"status": "queued", "job_id": str(job.id), "generation": env.desired_generation}


@app.patch("/api/v1/environments/{environment_id}/resources")
def update_environment_resources(
    environment_id: uuid.UUID,
    body: UpdateResourcesRequest,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)

    target_scaling = body.scaling_mode or env.scaling_mode
    target_cpu_req = (
        body.cpu_request_millicores
        if body.cpu_request_millicores is not None
        else env.cpu_request_millicores
    )
    target_hpa_min = (
        body.hpa_min_replicas if body.hpa_min_replicas is not None else env.hpa_min_replicas
    )
    target_hpa_max = (
        body.hpa_max_replicas if body.hpa_max_replicas is not None else env.hpa_max_replicas
    )
    validate_scaling_policy(
        scaling_mode=target_scaling,
        cpu_request_millicores=target_cpu_req,
        hpa_min_replicas=target_hpa_min,
        hpa_max_replicas=target_hpa_max,
        max_replicas_cap=settings.max_replicas_cap,
    )

    if body.cpu_request_millicores is not None:
        env.cpu_request_millicores = body.cpu_request_millicores
    if body.cpu_limit_millicores is not None:
        env.cpu_limit_millicores = body.cpu_limit_millicores
    if body.memory_request_mib is not None:
        env.memory_request_mib = body.memory_request_mib
    if body.memory_limit_mib is not None:
        env.memory_limit_mib = body.memory_limit_mib
    if body.desired_replicas is not None:
        env.desired_replicas = max(1, body.desired_replicas)
    env.scaling_mode = target_scaling
    env.hpa_min_replicas = target_hpa_min
    env.hpa_max_replicas = target_hpa_max
    if body.hpa_target_cpu_percent is not None:
        env.hpa_target_cpu_percent = max(10, min(95, body.hpa_target_cpu_percent))
    if body.idle_threshold_seconds is not None:
        env.idle_threshold_seconds = max(10, body.idle_threshold_seconds)
    if body.auto_repair_drift is not None:
        env.auto_repair_drift = body.auto_repair_drift

    db_session.commit()
    db_session.refresh(env)
    return _serialize_environment(env, settings.ghostship_public_port)


@app.delete("/api/v1/environments/{environment_id}", status_code=status.HTTP_202_ACCEPTED)
def delete_environment(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    env.tombstone = True
    env.desired_state = "deleted"
    env.observed_status = "deleting"
    env.desired_generation += 1
    cancel_queued_jobs_for_older_generations(
        db_session,
        environment_id=env.id,
        min_keep_generation=env.desired_generation,
        reason="Environment delete requested",
    )
    job, _ = enqueue_job_idempotently(
        db_session,
        environment_id=env.id,
        job_type="delete",
        generation=env.desired_generation,
        priority=30,
        max_attempts=settings.job_max_attempts,
        idempotency_key=f"env-delete:{env.id}:g{env.desired_generation}",
    )
    db_session.commit()
    return {"status": "deleting", "job_id": str(job.id), "generation": env.desired_generation}


# --- Env vars / secrets (always masked on read!) ---


@app.get("/api/v1/environments/{environment_id}/variables")
def list_environment_variables(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> list[dict[str, Any]]:
    env, _ = _get_owned_environment(db_session, environment_id, user)
    output: list[dict[str, Any]] = []
    for row in latest_variables(db_session, env.id).values():
        if row.kind == "deleted":
            continue
        output.append(
            {
                "key": row.key,
                "kind": row.kind,
                "version": row.version,
                "value": "••••" if row.kind == "secret" else row.plain_value,
            }
        )
    return output


def _save_variable_version(
    db_session: Session,
    environment_id: uuid.UUID,
    actor: str,
    key: str,
    value: str,
    kind: str,
    next_version: int,
) -> None:
    var = EnvironmentVariable(
        environment_id=environment_id,
        key=key,
        kind=kind,
        version=next_version,
        plain_value=value if kind == "config" else None,
        encrypted_value=encrypt_secret_value(value) if kind == "secret" else None,
    )
    db_session.add(var)
    _record_audit_log(
        db_session,
        actor=actor,
        action="env_var_updated",
        target_type="environment",
        target_id=str(environment_id),
        detail={"key": key, "kind": kind, "version": next_version},
    )


async def _read_env_file(request: Request) -> bytes:
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Send a dotenv file.")
    limit = get_settings().env_import_max_bytes
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > limit:
            raise HTTPException(413, f"File exceeds {limit} bytes.")
        content.extend(chunk)
    return bytes(content)


@app.post("/api/v1/environments/{environment_id}/variables/import")
def import_environment_secrets(
    environment_id: uuid.UUID,
    content: bytes = Depends(_read_env_file),
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
    if_match: str | None = Header(default=None),
    replace_all: bool = False,
) -> dict[str, Any]:
    env, _ = _get_owned_environment(db_session, environment_id, user)
    if env.kind != "production" or env.tombstone:
        raise HTTPException(409, "Import requires a production environment that still exists.")
    values = parse_env_file(content, get_settings().env_import_max_keys)
    if if_match is not None:
        db_session.refresh(env, with_for_update=True)
        if env.tombstone:
            raise HTTPException(409, "This environment was removed.")
    current = latest_variables(db_session, env.id)
    versions = {key: row.version for key, row in current.items()}
    active = {key: row.version for key, row in current.items() if row.kind != "deleted"}
    keys = [(key, active.get(key, 0)) for key in values]
    removed = sorted(active.keys() - values.keys()) if replace_all else []
    # Confirm the exact bytes, operation and version set, including omitted keys.
    revision = hmac.new(
        get_settings().session_signing_key.encode(),
        str((env.id, replace_all, sorted(versions.items()))).encode() + content,
        hashlib.sha256,
    ).hexdigest()
    if if_match is None:
        return {
            "keys": keys, "revision": revision, "removed": removed,
            "empty": [key for key, value in values.items() if not value],
        }
    if not hmac.compare_digest(if_match.encode(), revision.encode()):
        raise HTTPException(409, "Variables changed. Choose the file again to review changes.")
    for key in removed:
        _save_variable_version(db_session, env.id, user.email, key, "", "deleted", versions[key] + 1)
    for key in values:
        _save_variable_version(
            db_session, env.id, user.email, key, values[key], "secret", versions.get(key, 0) + 1
        )
    db_session.commit()
    return {"saved": len(keys)}


@app.post("/api/v1/environments/{environment_id}/variables", status_code=status.HTTP_201_CREATED)
def upsert_environment_variable(
    environment_id: uuid.UUID,
    body: UpsertEnvVarRequest,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    env, _ = _get_owned_environment(db_session, environment_id, user)
    db_session.refresh(env, with_for_update=True)
    if env.tombstone:
        raise HTTPException(409, "This environment was removed.")
    if "\0" in body.value or len(body.value.encode()) > get_settings().env_import_max_bytes:
        raise HTTPException(400, "Invalid or oversized variable value.")
    key = validate_env_key(body.key)
    max_version = db_session.execute(
        select(func.max(EnvironmentVariable.version)).where(
            EnvironmentVariable.environment_id == env.id,
            EnvironmentVariable.key == key,
        )
    ).scalar_one_or_none()
    next_version = int(max_version or 0) + 1

    _save_variable_version(db_session, env.id, user.email, key, body.value, body.kind, next_version)
    db_session.commit()
    return {
        "key": key,
        "kind": body.kind,
        "version": next_version,
        "value": "••••" if body.kind == "secret" else body.value,
    }


@app.delete("/api/v1/environments/{environment_id}/variables/{key}")
def delete_environment_variable(
    environment_id: uuid.UUID,
    key: str,
    version: int = Query(ge=1),
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, str]:
    env, _ = _get_owned_environment(db_session, environment_id, user)
    db_session.refresh(env, with_for_update=True)
    current = latest_variables(db_session, env.id).get(validate_env_key(key))
    if env.tombstone or not current or current.kind == "deleted" or current.version != version:
        raise HTTPException(409, "Variable changed or removed. Refresh before deleting.")
    _save_variable_version(db_session, env.id, user.email, current.key, "", "deleted", version + 1)
    db_session.commit()
    return {"status": "deleted"}


# --- Deployments, revisions, events, logs & metrics ---


def changed_revision_fields(current: Revision, previous: Revision) -> list[str]:
    before = previous.config_snapshot
    after = current.config_snapshot
    fields = []
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) == after.get(name):
            continue
        if name in ("config_env", "secret_versions"):
            old, new = before.get(name, {}), after.get(name, {})
            for key in sorted(old.keys() | new.keys()):
                if old.get(key) != new.get(key):
                    fields.append(f"{name}.{key}")
        else:
            fields.append(name)
    return fields


@app.get("/api/v1/environments/{environment_id}/revisions")
def list_environment_revisions(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> list[dict[str, Any]]:
    env, _ = _get_owned_environment(db_session, environment_id, user)
    revs = (
        db_session.execute(
            select(Revision)
            .where(Revision.environment_id == env.id)
            .order_by(Revision.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(r.id),
            "image_ref": r.image_ref,
            "commit_sha": r.commit_sha,
            "known_good": r.known_good,
            "changed_fields": changed_revision_fields(r, revs[index + 1])
            if index + 1 < len(revs) else [],
            "verified_at": r.verified_at.isoformat() if r.verified_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for index, r in enumerate(revs)
    ]


@app.get("/api/v1/environments/{environment_id}/deployments")
def list_environment_deployments(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> list[dict[str, Any]]:
    env, _ = _get_owned_environment(db_session, environment_id, user)
    deps = (
        db_session.execute(
            select(Deployment)
            .where(Deployment.environment_id == env.id)
            .order_by(Deployment.created_at.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    return [_serialize_deployment(dep) for dep in deps]


@app.get("/api/v1/deployments/{deployment_id}")
def get_deployment(
    deployment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    dep = db_session.get(Deployment, deployment_id)
    if dep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found")
    _get_owned_environment(db_session, dep.environment_id, user)
    return _serialize_deployment(dep)


@app.get("/api/v1/deployments/{deployment_id}/events")
async def get_deployment_events(
    deployment_id: uuid.UUID,
    request: Request,
    stream: bool = Query(default=False),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> Any:
    settings = get_settings()
    dep = db_session.get(Deployment, deployment_id)
    if dep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found")
    _get_owned_environment(db_session, dep.environment_id, user)

    cursor = parse_last_event_id(last_event_id_header)
    if stream:
        db_session.close()
        return StreamingResponse(
            stream_deployment_events_sse(
                request,
                deployment_id=deployment_id,
                last_event_id=cursor,
                heartbeat_seconds=settings.sse_heartbeat_seconds,
                max_stream_seconds=settings.sse_max_stream_seconds,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    events = (
        db_session.execute(
            select(DeploymentEvent)
            .where(DeploymentEvent.deployment_id == deployment_id, DeploymentEvent.id > cursor)
            .order_by(DeploymentEvent.id.asc())
            .limit(200)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": e.id,
            "seq": e.seq,
            "severity": e.severity,
            "event_type": e.event_type,
            "message": e.message,
            "detail": e.detail,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in events
    ]


@app.get("/api/v1/environments/{environment_id}/logs")
def get_environment_pod_logs(
    environment_id: uuid.UUID,
    request: Request,
    pod: str | None = Query(default=None),
    tail: int = Query(default=200),
    previous: bool = Query(default=False),
    stream: bool = Query(default=False),
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> Any:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    namespace = env.namespace
    db_session.close()
    k8s = KubernetesClientAdapter(
        kubeconfig_path=settings.kubeconfig_path,
        kube_context=settings.kube_context,
    )
    pods = k8s.list_pods_in_namespace(namespace)
    if pod and pod not in pods:
        raise HTTPException(404, "Pod unavailable. Choose a running pod.")
    target_pod = pod or (pods[0] if pods else None)
    if target_pod is None:
        return {
            "pods": [],
            "lines": [],
            "note": "No pods currently running (ephemeral logs unavailable)",
        }

    if stream:
        return StreamingResponse(
            stream_bounded_pod_logs_sse(
                request,
                provider=k8s,
                namespace=namespace,
                pod_name=target_pod,
                tail_lines=min(max(1, tail), settings.pod_log_max_tail_lines),
                max_stream_seconds=settings.sse_max_stream_seconds,
                previous=previous,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    lines = k8s.read_pod_logs(
        namespace,
        target_pod,
        tail_lines=min(max(1, tail), settings.pod_log_max_tail_lines),
        previous=previous,
    )
    return {
        "pods": pods,
        "selected_pod": target_pod,
        "lines": lines,
        "note": "Pod logs are ephemeral until Loki is configured; deployment events are durable.",
    }


@app.get("/api/v1/environments/{environment_id}/metrics")
def get_environment_metrics(
    environment_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    return fetch_environment_metrics_summary(
        settings.prometheus_base_url,
        env.namespace,
        timeout_seconds=settings.prometheus_timeout_seconds,
    )


@app.get("/api/v1/environments/{environment_id}/metrics/history")
def get_environment_metrics_history(
    environment_id: uuid.UUID,
    window_seconds: int = Query(default=1800, ge=300, le=86400),
    step_seconds: int = Query(default=120, ge=30, le=3600),
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    env, _ = _get_owned_environment(db_session, environment_id, user)
    return fetch_environment_memory_history(
        settings.prometheus_base_url,
        env.namespace,
        window_seconds=window_seconds,
        step_seconds=step_seconds,
        timeout_seconds=settings.prometheus_timeout_seconds,
    )


@app.get("/api/v1/jobs")
def list_jobs(
    state: str | None = Query(default=None),
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> list[dict[str, Any]]:
    query = (
        select(Job)
        .join(Environment, Environment.id == Job.environment_id)
        .join(Project, Project.id == Environment.project_id)
        .where(Project.owner_id == user.id)
        .order_by(Job.created_at.desc())
        .limit(100)
    )
    if state:
        query = query.where(Job.state == state)
    jobs = db_session.execute(query).scalars().all()
    return [
        {
            "id": str(j.id),
            "environment_id": str(j.environment_id),
            "deployment_id": str(j.deployment_id) if j.deployment_id else None,
            "job_type": j.job_type,
            "generation": j.generation,
            "state": j.state,
            "attempt": j.attempt,
            "max_attempts": j.max_attempts,
            "lease_owner": j.lease_owner,
            "lease_epoch": j.lease_epoch,
            "last_error_code": j.last_error_code,
            "last_error": j.last_error,
            "created_at": j.created_at.isoformat() if j.created_at else None,
        }
        for j in jobs
    ]


@app.post("/api/v1/jobs/{job_id}/retry")
def manual_retry_dead_letter(
    job_id: uuid.UUID,
    user: User = Depends(get_current_operator),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    job = db_session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    _get_owned_environment(db_session, job.environment_id, user)
    retried = retry_dead_letter_job(db_session, job_id)
    if retried is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only dead_letter jobs can be manually retried",
        )
    return {"id": str(retried.id), "state": retried.state}


# --- GitHub integration endpoints (M3 + M8) ---


@app.post("/integrations/github/webhook")
async def github_webhook(
    request: Request,
    event_type: str = Header(..., alias="X-GitHub-Event"),
    delivery_id: str | None = Header(default=None, alias="X-GitHub-Delivery"),
    signature: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    raw_body = await request.body()
    payload = await request.json()
    return process_github_webhook_event(
        db_session,
        raw_body=raw_body,
        payload=payload,
        event_type=event_type,
        delivery_id=delivery_id,
        signature_header=signature,
        settings=get_settings(),
    )


@app.post("/integrations/github/build-result")
async def github_build_result(
    request: Request,
    callback_token: str | None = Header(default=None, alias="X-GhostShip-Callback-Token"),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    payload = await request.json()
    github_client = GitHubApiClient(
        base_url=settings.github_api_base_url,
        api_token=settings.github_api_token,
        timeout_seconds=settings.github_api_timeout_seconds,
    )
    return process_verified_build_callback(
        db_session,
        payload=payload,
        callback_token=callback_token,
        github_client=github_client,
        settings=settings,
    )


# --- Internal Wake Gateway endpoints (M9 / Ghost Mode) ---


def _require_internal_token(
    token: str | None = Header(default=None, alias="X-GhostShip-Internal-Token"),
) -> None:
    expected = get_settings().internal_api_token
    if not token or not expected or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid internal gateway token",
        )


@app.get("/internal/routes/resolve")
def resolve_internal_route(
    host: str = Query(...),
    _: None = Depends(_require_internal_token),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    cleaned_host = host.split(":", 1)[0].strip().lower()
    env = db_session.execute(
        select(Environment).where(Environment.hostname == cleaned_host)
    ).scalar_one_or_none()
    if env is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown hostname")
    return {
        "environment_id": str(env.id),
        "namespace": env.namespace,
        "service_url": f"http://app.{env.namespace}.svc.cluster.local.:80",
        "desired_state": env.desired_state,
        "observed_status": env.observed_status,
        "scaling_mode": env.scaling_mode,
        "tombstone": env.tombstone,
    }


@app.post("/internal/routes/check-or-wake")
def check_or_wake_route(
    host: str = Query(...),
    _: None = Depends(_require_internal_token),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """Combine lookup and single-flight wake in one request."""
    cleaned_host = host.split(":", 1)[0].strip().lower()
    env = db_session.execute(
        select(Environment).where(Environment.hostname == cleaned_host)
    ).scalar_one_or_none()
    if env is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown hostname")

    route_info: dict[str, Any] = {
        "environment_id": str(env.id),
        "namespace": env.namespace,
        "service_url": f"http://app.{env.namespace}.svc.cluster.local.:80",
        "desired_state": env.desired_state,
        "observed_status": env.observed_status,
        "scaling_mode": env.scaling_mode,
        "tombstone": env.tombstone,
    }
    if (
        not env.tombstone
        and env.desired_state != "stopped"
        and env.desired_state != "deleted"
        and (env.desired_state == "sleeping" or env.observed_status in ("sleeping", "waking"))
    ):
        settings = get_settings()
        result = request_single_flight_environment_wake(
            db_session,
            environment_id=env.id,
            max_attempts=settings.job_max_attempts,
        )
        route_info["wake"] = {
            "outcome": result.outcome,
            "environment_status": result.environment_status,
            "wake_epoch": result.wake_epoch,
            "job_id": result.job_id,
            "retry_after_seconds": result.retry_after_seconds,
            "reason": result.reason,
        }
    return route_info


@app.post("/internal/environments/{environment_id}/wake")
def trigger_internal_wake(
    environment_id: uuid.UUID,
    _: None = Depends(_require_internal_token),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = get_settings()
    result = request_single_flight_environment_wake(
        db_session,
        environment_id=environment_id,
        max_attempts=settings.job_max_attempts,
    )
    return {
        "outcome": result.outcome,
        "environment_status": result.environment_status,
        "wake_epoch": result.wake_epoch,
        "job_id": result.job_id,
        "retry_after_seconds": result.retry_after_seconds,
        "reason": result.reason,
    }


@app.post("/internal/environments/{environment_id}/activity")
def update_internal_activity(
    environment_id: uuid.UUID,
    body: ActivityUpdateRequest,
    _: None = Depends(_require_internal_token),
    db_session: Session = Depends(get_db_session),
) -> dict[str, Any]:
    env = db_session.get(Environment, environment_id)
    if env is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Environment not found")
    env.in_flight_requests = max(0, env.in_flight_requests + body.in_flight_delta)
    if body.touch_activity:
        env.last_activity_at = datetime.now(UTC)
    db_session.commit()
    return {"in_flight_requests": env.in_flight_requests}
