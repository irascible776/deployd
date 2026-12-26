"""Main deployment worker execution checklist (M1-M10).

Reads straight down from top to bottom:
1. Claim job -> acquire per-env lease lock -> start heartbeat thread.
2. Check generation/tombstone safety.
3. Dispatch by job_type (deploy / stop / start / restart / sleep / wake / delete / scale).
4. Verify Kubernetes rollout health and auto-rollback failed updates when a prior revision exists.
5. Finalize DB state conditionally on (worker_id, lease_epoch) — stale workers cannot write!
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.config import GhostShipSettings
from app.db.database import get_session_factory
from app.db.models import Deployment, Environment, Job, Project, Revision
from app.deployments.deployment_service import build_workload_spec_from_revision
from app.deployments.state_machine import (
    can_start_automatic_rollback,
    validate_deployment_transition,
)
from app.errors import GhostShipError, PermanentDeploymentError, StaleLeaseError
from app.hibernation.idle_watcher import is_environment_eligible_for_hibernation
from app.jobs.environment_lock import (
    AcquiredEnvironmentLock,
    check_environment_lock_still_owned,
    release_environment_lock,
    renew_environment_lock,
    try_acquire_environment_lock,
)
from app.jobs.job_queue import (
    complete_job_with_fence,
    extend_job_lease_heartbeat,
    requeue_job_with_backoff,
)
from app.jobs.retry_policy import calculate_retry_backoff_seconds, should_retry_error
from app.logs.event_stream import record_deployment_event
from app.monitoring.metrics_registry import (
    DEPLOY_DURATION_SECONDS,
    JOB_CLAIMS_TOTAL,
    JOB_DEAD_LETTER_TOTAL,
    JOB_RETRIES_TOTAL,
    ROLLBACKS_TOTAL,
    WAKE_DURATION_SECONDS,
)
from app.orchestrator.kubernetes_client import KubernetesClientAdapter
from app.orchestrator.manifest_builder import (
    APP_RESOURCE_NAME,
    CONFIGMAP_NAME,
    GENERATION_ANNOTATION,
    SECRET_NAME,
    build_configmap_manifest,
    build_deployment_manifest,
    build_hpa_manifest,
    build_ingress_manifest,
    build_limit_range_manifest,
    build_namespace_manifest,
    build_network_policy_manifest,
    build_resource_quota_manifest,
    build_secret_manifest,
    build_service_manifest,
    build_wake_gateway_ingress_manifest,
    build_wake_gateway_ingress_name,
)

logger = logging.getLogger(__name__)


class LeaseHeartbeatThread:
    """Extends both job lease and environment lock while long K8s waits execute."""

    def __init__(
        self,
        *,
        job_id: uuid.UUID,
        worker_id: str,
        lease_epoch: int,
        env_lock: AcquiredEnvironmentLock,
        settings: GhostShipSettings,
    ) -> None:
        self.job_id = job_id
        self.worker_id = worker_id
        self.lease_epoch = lease_epoch
        self.env_lock = env_lock
        self.settings = settings
        self.lease_lost = threading.Event()
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._thread.join(timeout=2.0)

    def _run(self) -> None:
        session_factory = get_session_factory()
        while not self._stop_event.wait(self.settings.job_heartbeat_seconds):
            try:
                with session_factory() as session:
                    job_ok = extend_job_lease_heartbeat(
                        session,
                        job_id=self.job_id,
                        worker_id=self.worker_id,
                        lease_epoch=self.lease_epoch,
                        lease_seconds=self.settings.job_lease_seconds,
                    )
                    lock_ok = renew_environment_lock(
                        session,
                        self.env_lock,
                        lease_seconds=self.settings.job_lease_seconds,
                    )
                    if not job_ok or not lock_ok:
                        self.lease_lost.set()
                        return
            except Exception as error:
                logger.warning(
                    "Heartbeat renewal failed",
                    extra={
                        "job_id": str(self.job_id),
                        "worker_id": self.worker_id,
                        "lease_epoch": self.lease_epoch,
                        "detail": {"error": str(error)},
                    },
                )


def process_claimed_job(
    job: Job,
    *,
    worker_id: str,
    k8s_client: KubernetesClientAdapter,
    settings: GhostShipSettings,
) -> str:
    """Execute one claimed job safely with env lock, heartbeat, and fenced DB writes."""
    session_factory = get_session_factory()
    JOB_CLAIMS_TOTAL.labels(job_type=job.job_type).inc()

    # Step 1: Acquire per-environment serialization lock (ADR 002).
    with session_factory() as session:
        env_lock = try_acquire_environment_lock(
            session,
            environment_id=job.environment_id,
            job_id=job.id,
            worker_id=worker_id,
            lease_seconds=settings.job_lease_seconds,
        )
    if env_lock is None:
        with session_factory() as session:
            requeue_job_with_backoff(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                delay_seconds=1.0,
                error_code="ENV_LOCK_BUSY",
                error_message="Another job holds this environment lock; requeued",
                decrement_attempt=True,
            )
        return "requeued_lock_busy"

    heartbeat = LeaseHeartbeatThread(
        job_id=job.id,
        worker_id=worker_id,
        lease_epoch=job.lease_epoch,
        env_lock=env_lock,
        settings=settings,
    )
    heartbeat.start()

    try:
        outcome = _execute_job_under_lock(
            job=job,
            worker_id=worker_id,
            env_lock=env_lock,
            lease_lost=heartbeat.lease_lost,
            k8s_client=k8s_client,
            settings=settings,
        )
        return outcome
    except StaleLeaseError as error:
        logger.warning(
            "Aborting stale worker execution without finalizing DB",
            extra={
                "job_id": str(job.id),
                "environment_id": str(job.environment_id),
                "worker_id": worker_id,
                "lease_epoch": job.lease_epoch,
                "error_code": error.code,
            },
        )
        return "aborted_stale_lease"
    except Exception as error:
        return _handle_job_exception(
            job=job,
            worker_id=worker_id,
            error=error,
            settings=settings,
        )
    finally:
        heartbeat.stop()
        with session_factory() as session:
            release_environment_lock(session, env_lock)


def _ensure_still_fenced(
    session: Session,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
) -> None:
    if lease_lost.is_set() or not check_environment_lock_still_owned(session, env_lock):
        raise StaleLeaseError("Worker lost environment lease mid-execution")


def _execute_job_under_lock(
    *,
    job: Job,
    worker_id: str,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
    k8s_client: KubernetesClientAdapter,
    settings: GhostShipSettings,
) -> str:
    session_factory = get_session_factory()
    if job.job_type == "network":
        # Read current permissions under the environment lease. Never restart
        # the workload or advance its release generation for an access change.
        with session_factory() as session:
            _ensure_still_fenced(session, env_lock, lease_lost)
            env = session.get(Environment, job.environment_id)
            spec = None
            if env and not env.tombstone and env.desired_state != "deleted" and (job.payload.get("reason") != "drift_repair" or (env.auto_repair_drift and env.desired_generation == job.generation)):
                revision_id = env.active_revision_id or env.desired_revision_id
                revision = session.get(Revision, revision_id) if revision_id else None
                project = session.get(Project, env.project_id)
                if revision and project:
                    spec = build_workload_spec_from_revision(
                        session, project, env, revision, env.desired_generation, settings
                    )
        if spec:
            k8s_client.apply_namespaced_object(
                kind="NetworkPolicy", namespace=spec.namespace, name="isolate-environment",
                manifest=build_network_policy_manifest(spec), environment_id=spec.environment_id,
            )
        with session_factory() as session:
            _ensure_still_fenced(session, env_lock, lease_lost)
            complete_job_with_fence(
                session, job_id=job.id, worker_id=worker_id, lease_epoch=job.lease_epoch,
                final_state="succeeded" if spec else "cancelled",
            )
        return "network_updated" if spec else "cancelled"
    if job.job_type == "delete":
        return _run_delete_job(job, worker_id, env_lock, lease_lost, k8s_client)
    if job.job_type == "stop":
        return _run_stop_job(job, worker_id, env_lock, lease_lost, k8s_client)
    if job.job_type == "sleep":
        return _run_sleep_job(job, worker_id, env_lock, lease_lost, k8s_client, settings)
    if job.job_type == "wake":
        return _run_wake_job(job, worker_id, env_lock, lease_lost, k8s_client, settings)
    if job.job_type == "start":
        return _run_start_job(job, worker_id, env_lock, lease_lost, k8s_client, settings)
    if job.job_type in ("deploy", "scale"):
        return _run_deploy_job(job, worker_id, env_lock, lease_lost, k8s_client, settings)

    with session_factory() as session:
        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state="failed",
            error_code="UNKNOWN_JOB_TYPE",
            error_message=f"Unsupported job_type '{job.job_type}'",
        )
    return "failed_unknown_type"


def _apply_full_workload_manifests(
    k8s_client: KubernetesClientAdapter,
    spec: Any,
) -> None:
    """Apply namespace, isolation, config, Deployment, Service, Ingress, and optional HPA."""
    k8s_client.ensure_namespace(build_namespace_manifest(spec), spec.environment_id)
    k8s_client.apply_namespaced_object(
        kind="ResourceQuota",
        namespace=spec.namespace,
        name="env-quota",
        manifest=build_resource_quota_manifest(spec),
        environment_id=spec.environment_id,
    )
    k8s_client.apply_namespaced_object(
        kind="LimitRange",
        namespace=spec.namespace,
        name="env-limits",
        manifest=build_limit_range_manifest(spec),
        environment_id=spec.environment_id,
    )
    k8s_client.apply_namespaced_object(
        kind="NetworkPolicy",
        namespace=spec.namespace,
        name="isolate-environment",
        manifest=build_network_policy_manifest(spec),
        environment_id=spec.environment_id,
    )
    # Replace both objects even when empty to clear the last removed key.
    k8s_client.apply_namespaced_object(
        kind="ConfigMap",
        namespace=spec.namespace,
        name=CONFIGMAP_NAME,
        manifest=build_configmap_manifest(spec),
        environment_id=spec.environment_id,
    )
    k8s_client.apply_namespaced_object(
        kind="Secret",
        namespace=spec.namespace,
        name=SECRET_NAME,
        manifest=build_secret_manifest(spec),
        environment_id=spec.environment_id,
    )
    k8s_client.apply_namespaced_object(
        kind="Deployment",
        namespace=spec.namespace,
        name=APP_RESOURCE_NAME,
        manifest=build_deployment_manifest(spec),
        environment_id=spec.environment_id,
    )
    k8s_client.apply_namespaced_object(
        kind="Service",
        namespace=spec.namespace,
        name=APP_RESOURCE_NAME,
        manifest=build_service_manifest(spec),
        environment_id=spec.environment_id,
    )
    wake_ns = "gs-platform"
    wake_ingress_name = build_wake_gateway_ingress_name(spec.environment_id)
    if spec.scaling_mode == "hibernate" and spec.wake_gateway_service_name and spec.wake_gateway_port:
        k8s_client.delete_ingress_if_owned(spec.namespace, APP_RESOURCE_NAME, spec.environment_id)
        k8s_client.apply_namespaced_object(
            kind="Ingress",
            namespace=wake_ns,
            name=wake_ingress_name,
            manifest=build_wake_gateway_ingress_manifest(spec, wake_gateway_namespace=wake_ns),
            environment_id=spec.environment_id,
        )
    else:
        k8s_client.delete_ingress_if_owned(wake_ns, wake_ingress_name, spec.environment_id)
        k8s_client.apply_namespaced_object(
            kind="Ingress",
            namespace=spec.namespace,
            name=APP_RESOURCE_NAME,
            manifest=build_ingress_manifest(spec),
            environment_id=spec.environment_id,
        )
    if spec.scaling_mode == "hpa":
        k8s_client.apply_namespaced_object(
            kind="HorizontalPodAutoscaler",
            namespace=spec.namespace,
            name=APP_RESOURCE_NAME,
            manifest=build_hpa_manifest(spec),
            environment_id=spec.environment_id,
        )
    else:
        k8s_client.delete_hpa_if_owned(spec.namespace, spec.environment_id)


def _wait_for_rollout_health(
    *,
    k8s_client: KubernetesClientAdapter,
    namespace: str,
    expected_generation: int,
    expected_image_ref: str,
    expected_min_replicas: int,
    timeout_seconds: int,
    poll_interval_seconds: float,
    lease_lost: threading.Event,
) -> tuple[bool, str]:
    """Wait until Deployment observedGeneration, image digest, replicas, and endpoints are ready."""
    deadline = time.monotonic() + timeout_seconds
    last_reason = "Timed out waiting for rollout readiness"

    while time.monotonic() < deadline:
        if lease_lost.is_set():
            raise StaleLeaseError("Worker lost lease while waiting on rollout")

        observed = k8s_client.observe_deployment_state(namespace)
        if not observed.exists:
            last_reason = "Deployment not found in Kubernetes"
            time.sleep(poll_interval_seconds)
            continue

        if expected_min_replicas == 0:
            if (
                observed.observed_generation >= observed.metadata_generation
                and observed.ready_replicas == 0
                and observed.ready_endpoint_count == 0
            ):
                return True, "Scaled down to 0 replicas"
            last_reason = f"Waiting for scale-down (ready={observed.ready_replicas})"
            time.sleep(poll_interval_seconds)
            continue

        gen_matches = observed.annotations.get(GENERATION_ANNOTATION) == str(expected_generation)
        image_matches = observed.image_ref == expected_image_ref
        generation_synced = observed.observed_generation >= observed.metadata_generation
        # Critical RollingUpdate check (mirrors kubectl rollout status):
        # During maxUnavailable=0/maxSurge=1, updated_replicas=1 and ready_replicas=1 can BOTH
        # be true while the NEW pod is unready (the OLD pod keeps ready/available=1!).
        # Requiring total_replicas == updated_replicas and unavailable_replicas == 0 guarantees
        # the old ReplicaSet has scaled down and EVERY live pod is on the new revision and ready.
        no_old_replicas_left = (
            observed.total_replicas == observed.updated_replicas
            and observed.unavailable_replicas == 0
        )
        replicas_ready = (
            observed.updated_replicas >= expected_min_replicas
            and observed.ready_replicas >= expected_min_replicas
            and observed.available_replicas >= expected_min_replicas
            and observed.ready_endpoint_count >= 1
            and no_old_replicas_left
        )
        if gen_matches and image_matches and generation_synced and replicas_ready:
            return True, "Rollout healthy and endpoints ready"

        if observed.pod_failure_reasons:
            last_reason = "; ".join(observed.pod_failure_reasons[:3])
        else:
            last_reason = (
                f"total={observed.total_replicas} updated={observed.updated_replicas}/"
                f"{expected_min_replicas} ready={observed.ready_replicas} "
                f"unavailable={observed.unavailable_replicas} "
                f"endpoints={observed.ready_endpoint_count}"
            )
        if observed.ready_path and observed.container_port:
            last_reason += (
                f". Check readiness at {observed.ready_path} on port {observed.container_port}"
                " and bind to 0.0.0.0"
            )
        time.sleep(poll_interval_seconds)

    return False, last_reason


def _run_deploy_job(
    job: Job,
    worker_id: str,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
    k8s_client: KubernetesClientAdapter,
    settings: GhostShipSettings,
) -> str:
    session_factory = get_session_factory()
    started = time.monotonic()

    # Phase 1: Validate generation/tombstone and transition deployment queued -> deploying.
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        project = session.get(Project, env.project_id) if env else None
        deployment = session.get(Deployment, job.deployment_id) if job.deployment_id else None
        if env is None or project is None:
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="cancelled",
                error_code="ENV_DELETED",
                error_message="Environment no longer exists",
            )
            return "cancelled_missing_env"

        if (
            (job.payload.get("reason") == "drift_repair" and not env.auto_repair_drift)
            or env.tombstone
            or env.desired_state == "deleted"
            or job.generation < env.desired_generation
        ):
            if deployment is not None:
                deployment.status = "superseded"
                deployment.finished_at = datetime.now(UTC)
                record_deployment_event(
                    session,
                    environment_id=env.id,
                    deployment_id=deployment.id,
                    event_type="deployment_superseded",
                    message=(
                        f"Skipped stale generation {job.generation} "
                        f"(current={env.desired_generation}, tombstone={env.tombstone})"
                    ),
                )
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="succeeded",
            )
            return "superseded"

        revision_id = (
            deployment.revision_id
            if deployment is not None
            else (
                uuid.UUID(job.payload["revision_id"])
                if "revision_id" in job.payload
                else env.desired_revision_id
            )
        )
        revision = session.get(Revision, revision_id) if revision_id else None
        if revision is None:
            raise PermanentDeploymentError("REVISION_NOT_FOUND", "Target revision missing in DB")

        previous_revision = (
            session.get(Revision, deployment.previous_revision_id)
            if deployment is not None and deployment.previous_revision_id
            else None
        )

        spec = build_workload_spec_from_revision(
            session, project, env, revision, job.generation, settings
        )
        previous_spec = (
            build_workload_spec_from_revision(
                session, project, env, previous_revision, job.generation, settings
            )
            if previous_revision is not None
            else None
        )

        if deployment is not None and deployment.status == "queued":
            validate_deployment_transition(deployment.status, "validating")
            deployment.status = "validating"
            deployment.started_at = datetime.now(UTC)
            validate_deployment_transition(deployment.status, "deploying")
            deployment.status = "deploying"
            record_deployment_event(
                session,
                environment_id=env.id,
                deployment_id=deployment.id,
                event_type="deploy_apply_started",
                message=f"Applying Kubernetes manifests for generation {job.generation}",
                detail={"image_ref": spec.image_ref, "namespace": spec.namespace},
            )
        env.observed_status = "updating"
        session.commit()

    # Phase 2: Apply Kubernetes manifests with NO open DB transaction!
    _apply_full_workload_manifests(k8s_client, spec)

    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        if job.deployment_id is not None:
            deployment = session.get(Deployment, job.deployment_id)
            if deployment is not None and deployment.status == "deploying":
                validate_deployment_transition(deployment.status, "verifying")
                deployment.status = "verifying"
                record_deployment_event(
                    session,
                    environment_id=job.environment_id,
                    deployment_id=deployment.id,
                    event_type="rollout_verifying",
                    message="Waiting for readiness probes and Service endpoints",
                )
        session.commit()

    # Phase 3: Watch rollout health.
    expected_min = spec.hpa_min_replicas if spec.scaling_mode == "hpa" else max(0, spec.replicas)
    healthy, reason = _wait_for_rollout_health(
        k8s_client=k8s_client,
        namespace=spec.namespace,
        expected_generation=job.generation,
        expected_image_ref=spec.image_ref,
        expected_min_replicas=expected_min,
        timeout_seconds=spec.rollout_timeout_seconds,
        poll_interval_seconds=settings.rollout_poll_interval_seconds,
        lease_lost=lease_lost,
    )

    if healthy:
        with session_factory() as session:
            _ensure_still_fenced(session, env_lock, lease_lost)
            env = session.get(Environment, job.environment_id)
            if env is not None and job.generation == env.desired_generation and not env.tombstone:
                rev = session.get(Revision, uuid.UUID(spec.revision_id))
                if rev is not None:
                    rev.known_good = True
                    rev.verified_at = datetime.now(UTC)
                    env.active_revision_id = rev.id
                env.observed_generation = job.generation
                env.observed_status = "running" if expected_min > 0 else env.desired_state
                env.drift_summary = []
                env.last_observed_at = datetime.now(UTC)
                env.last_activity_at = env.last_activity_at or datetime.now(UTC)

                if job.deployment_id is not None:
                    dep = session.get(Deployment, job.deployment_id)
                    if dep is not None:
                        if dep.status in ("queued", "validating", "deploying", "verifying"):
                            dep.status = "active"
                        dep.finished_at = datetime.now(UTC)
                        if dep.cause == "manual_rollback":
                            ROLLBACKS_TOTAL.labels(trigger="manual", outcome="rolled_back").inc()
                        record_deployment_event(
                            session,
                            environment_id=env.id,
                            deployment_id=dep.id,
                            event_type="deployment_active",
                            message=f"Generation {job.generation} is healthy and serving traffic",
                            detail={"image_ref": spec.image_ref},
                        )
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="succeeded",
            )
        DEPLOY_DURATION_SECONDS.labels(outcome="active").observe(time.monotonic() - started)
        return "active"

    # Phase 4: Failed rollout -> auto-rollback if a prior known-good revision exists (F3).
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        dep = session.get(Deployment, job.deployment_id) if job.deployment_id else None
        env = session.get(Environment, job.environment_id)
        if dep is not None:
            dep.status = "failed"
            dep.error_code = "ROLLOUT_UNHEALTHY"
            dep.error_reason = reason
            record_deployment_event(
                session,
                environment_id=job.environment_id,
                deployment_id=dep.id,
                severity="error",
                event_type="rollout_failed",
                message=f"Rollout failed health verification: {reason}",
            )

        has_prior = dep is not None and can_start_automatic_rollback(
            dep.status, dep.previous_revision_id
        )
        if not has_prior or previous_spec is None:
            # First-ever deploy failure: never invent a previous version!
            if dep is not None:
                dep.finished_at = datetime.now(UTC)
            if env is not None and job.generation == env.desired_generation:
                env.observed_status = "degraded"
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="failed",
                error_code="ROLLOUT_UNHEALTHY",
                error_message=reason,
            )
            DEPLOY_DURATION_SECONDS.labels(outcome="failed").observe(time.monotonic() - started)
            return "failed_no_previous"

        validate_deployment_transition(dep.status, "rolling_back")
        dep.status = "rolling_back"
        dep.rollback_status = "in_progress"
        record_deployment_event(
            session,
            environment_id=job.environment_id,
            deployment_id=dep.id,
            severity="warning",
            event_type="rollback_started",
            message="Automatically rolling back to last known-good revision",
            detail={"target_image": previous_spec.image_ref},
        )
        session.commit()

    # Apply prior known-good revision and VERIFY it recovers!
    _apply_full_workload_manifests(k8s_client, previous_spec)
    rollback_healthy, rollback_reason = _wait_for_rollout_health(
        k8s_client=k8s_client,
        namespace=previous_spec.namespace,
        expected_generation=previous_spec.generation,
        expected_image_ref=previous_spec.image_ref,
        expected_min_replicas=(
            previous_spec.hpa_min_replicas
            if previous_spec.scaling_mode == "hpa"
            else max(1, previous_spec.replicas)
        ),
        timeout_seconds=previous_spec.rollout_timeout_seconds,
        poll_interval_seconds=settings.rollout_poll_interval_seconds,
        lease_lost=lease_lost,
    )

    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        dep = session.get(Deployment, job.deployment_id) if job.deployment_id else None
        env = session.get(Environment, job.environment_id)
        final_dep_status = "rolled_back" if rollback_healthy else "rollback_failed"
        ROLLBACKS_TOTAL.labels(trigger="auto", outcome=final_dep_status).inc()
        if dep is not None:
            validate_deployment_transition(dep.status, final_dep_status)
            dep.status = final_dep_status
            dep.rollback_status = final_dep_status
            dep.finished_at = datetime.now(UTC)
            record_deployment_event(
                session,
                environment_id=job.environment_id,
                deployment_id=dep.id,
                severity="info" if rollback_healthy else "error",
                event_type=final_dep_status,
                message=(
                    f"Automatic rollback verified healthy ({previous_spec.image_ref})"
                    if rollback_healthy
                    else f"Automatic rollback FAILED: {rollback_reason}"
                ),
            )
        if env is not None and job.generation == env.desired_generation:
            env.observed_status = "running" if rollback_healthy else "degraded"
            if rollback_healthy:
                env.active_revision_id = uuid.UUID(previous_spec.revision_id)
                env.desired_revision_id = env.active_revision_id
                env.observed_generation = job.generation

        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state="failed",
            error_code="ROLLOUT_UNHEALTHY" if rollback_healthy else "ROLLBACK_FAILED",
            error_message=reason if rollback_healthy else rollback_reason,
        )
    DEPLOY_DURATION_SECONDS.labels(outcome=final_dep_status).observe(time.monotonic() - started)
    return final_dep_status


def _run_stop_job(
    job: Job,
    worker_id: str,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
    k8s_client: KubernetesClientAdapter,
) -> str:
    session_factory = get_session_factory()
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env is None:
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="succeeded",
            )
            return "stopped_missing_env"
        namespace = env.namespace
        env_id_str = str(env.id)

    # ADR 005: remove HPA FIRST when explicitly stopping an HPA-managed app!
    k8s_client.delete_hpa_if_owned(namespace, env_id_str)
    observed = k8s_client.observe_deployment_state(namespace)
    if observed.exists:
        k8s_client.scale_deployment_replicas(namespace, env_id_str, 0)

    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env and env.desired_state == "stopped" and env.desired_generation == job.generation:
            env.observed_generation = job.generation
            env.observed_status = "stopped"
            record_deployment_event(
                session,
                environment_id=env.id,
                event_type="environment_stopped",
                message="Environment scaled to 0 (explicit stop; will not auto-wake)",
            )
        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state="succeeded",
        )
    return "stopped"


def _run_start_job(
    job: Job,
    worker_id: str,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
    k8s_client: KubernetesClientAdapter,
    settings: GhostShipSettings,
) -> str:
    session_factory = get_session_factory()
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        project = session.get(Project, env.project_id) if env else None
        rev_id = (env.active_revision_id or env.desired_revision_id) if env else None
        rev = session.get(Revision, rev_id) if rev_id else None
        if env is None or project is None or rev is None:
            raise PermanentDeploymentError("NO_REVISION_TO_START", "No retained revision to start")
        target_replicas = max(1, env.desired_replicas)
        spec = build_workload_spec_from_revision(
            session,
            project,
            env,
            rev,
            env.desired_generation,
            settings,
            replicas_override=target_replicas,
        )

    _apply_full_workload_manifests(k8s_client, spec)
    healthy, reason = _wait_for_rollout_health(
        k8s_client=k8s_client,
        namespace=spec.namespace,
        expected_generation=spec.generation,
        expected_image_ref=spec.image_ref,
        expected_min_replicas=spec.hpa_min_replicas
        if spec.scaling_mode == "hpa"
        else target_replicas,
        timeout_seconds=spec.rollout_timeout_seconds,
        poll_interval_seconds=settings.rollout_poll_interval_seconds,
        lease_lost=lease_lost,
    )
    if not healthy:
        raise PermanentDeploymentError("START_FAILED", reason)

    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env and env.desired_state == "running" and env.desired_generation == job.generation:
            env.observed_generation = job.generation
            env.observed_status = "running"
            env.last_activity_at = datetime.now(UTC)
            record_deployment_event(
                session,
                environment_id=env.id,
                event_type="environment_started",
                message=f"Environment started with {target_replicas} ready replica(s)",
            )
        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state="succeeded",
        )
    return "started"


def _run_sleep_job(
    job: Job,
    worker_id: str,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
    k8s_client: KubernetesClientAdapter,
    settings: GhostShipSettings,
) -> str:
    """Recheck activity inside the lock to avoid racing with an incoming wake request."""
    session_factory = get_session_factory()
    expected_epoch = int(job.payload.get("expected_wake_epoch", 0))
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env is None:
            complete_job_with_fence(
                session, job_id=job.id, worker_id=worker_id, lease_epoch=job.lease_epoch
            )
            return "sleep_skipped_missing"

        eligible, why_not = is_environment_eligible_for_hibernation(
            env,
            now=datetime.now(UTC),
            metrics_stale_after_seconds=settings.metrics_stale_after_seconds,
        )
        if not eligible or env.wake_epoch != expected_epoch:
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="cancelled",
                error_code="SLEEP_ABORTED_ACTIVITY",
                error_message=why_not if not eligible else "Wake epoch advanced before sleep",
            )
            return "sleep_aborted"
        namespace = env.namespace
        env_id_str = str(env.id)

    k8s_client.scale_deployment_replicas(namespace, env_id_str, 0)

    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env is not None and env.wake_epoch == expected_epoch and env.desired_state == "running":
            # Guard against a request that arrived mid-scale: only sleep if still zero in-flight!
            if env.in_flight_requests == 0:
                env.desired_state = "sleeping"
                env.observed_status = "sleeping"
                record_deployment_event(
                    session,
                    environment_id=env.id,
                    event_type="ghost_sleeping",
                    message="Ghost Mode scaled idle environment to 0 replicas",
                )
            else:
                k8s_client.scale_deployment_replicas(
                    namespace, env_id_str, max(1, env.desired_replicas)
                )
        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state="succeeded",
        )
    return "sleeping"


def _run_wake_job(
    job: Job,
    worker_id: str,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
    k8s_client: KubernetesClientAdapter,
    settings: GhostShipSettings,
) -> str:
    started = time.monotonic()
    session_factory = get_session_factory()
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env is None or env.tombstone or env.desired_state in ("stopped", "deleted"):
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="cancelled",
                error_code="WAKE_CANCELLED",
                error_message="Environment is stopped or deleted",
            )
            return "wake_cancelled"
        namespace = env.namespace
        env_id_str = str(env.id)
        target_replicas = max(1, env.desired_replicas)
        generation = env.desired_generation
        rev = session.get(Revision, env.active_revision_id) if env.active_revision_id else None
        if rev is None:
            raise PermanentDeploymentError(
                "NO_ACTIVE_REVISION", "Cannot wake without an active revision"
            )
        expected_image = rev.image_ref

    k8s_client.scale_deployment_replicas(namespace, env_id_str, target_replicas)
    healthy, reason = _wait_for_rollout_health(
        k8s_client=k8s_client,
        namespace=namespace,
        expected_generation=generation,
        expected_image_ref=expected_image,
        expected_min_replicas=target_replicas,
        timeout_seconds=settings.rollout_timeout_seconds,
        poll_interval_seconds=1.0,
        lease_lost=lease_lost,
    )
    if not healthy:
        raise PermanentDeploymentError("WAKE_FAILED", reason)

    duration = time.monotonic() - started
    WAKE_DURATION_SECONDS.observe(duration)
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env is not None and env.desired_state == "running":
            env.observed_status = "running"
            # Reset idle timer so the app doesn't sleep right after waking.
            env.last_activity_at = datetime.now(UTC)
            record_deployment_event(
                session,
                environment_id=env.id,
                event_type="ghost_awake",
                message=f"Ghost Mode wake completed in {round(duration, 2)}s",
                detail={"wake_epoch": job.wake_epoch, "duration_seconds": round(duration, 2)},
            )
        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state="succeeded",
        )
    return "awake"


def _run_delete_job(
    job: Job,
    worker_id: str,
    env_lock: AcquiredEnvironmentLock,
    lease_lost: threading.Event,
    k8s_client: KubernetesClientAdapter,
) -> str:
    session_factory = get_session_factory()
    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env is None:
            complete_job_with_fence(
                session, job_id=job.id, worker_id=worker_id, lease_epoch=job.lease_epoch
            )
            return "deleted_missing_env"
        if not env.tombstone and env.desired_state != "deleted":
            # A reopened PR or newer intent cancelled this delete before it ran.
            complete_job_with_fence(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                final_state="cancelled",
                error_code="DELETE_SUPERSEDED",
                error_message="Environment is no longer marked deleted",
            )
            return "delete_superseded"
        namespace = env.namespace
        env_id_str = str(env.id)

    k8s_client.delete_ingress_if_owned(
        "gs-platform", build_wake_gateway_ingress_name(env_id_str), env_id_str
    )
    deleted = k8s_client.delete_owned_namespace(namespace, env_id_str)

    with session_factory() as session:
        _ensure_still_fenced(session, env_lock, lease_lost)
        env = session.get(Environment, job.environment_id)
        if env is not None:
            env.observed_status = "deleted"
            env.drift_summary = []
            record_deployment_event(
                session,
                environment_id=env.id,
                event_type="environment_deleted",
                message=(
                    f"Deleted owned namespace '{namespace}'"
                    if deleted
                    else f"Owned namespace '{namespace}' was already absent"
                ),
            )
        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state="succeeded",
        )
    return "deleted"


def _handle_job_exception(
    *,
    job: Job,
    worker_id: str,
    error: Exception,
    settings: GhostShipSettings,
) -> str:
    error_code = error.code if isinstance(error, GhostShipError) else type(error).__name__
    error_message = str(error)
    retryable = should_retry_error(error, job.attempt, job.max_attempts)
    session_factory = get_session_factory()

    with session_factory() as session:
        if retryable:
            delay = calculate_retry_backoff_seconds(
                job.attempt,
                base_seconds=settings.job_retry_base_seconds,
                max_seconds=settings.job_retry_max_seconds,
            )
            requeue_job_with_backoff(
                session,
                job_id=job.id,
                worker_id=worker_id,
                lease_epoch=job.lease_epoch,
                delay_seconds=delay,
                error_code=error_code,
                error_message=error_message,
            )
            JOB_RETRIES_TOTAL.labels(job_type=job.job_type, reason=error_code).inc()
            record_deployment_event(
                session,
                environment_id=job.environment_id,
                deployment_id=job.deployment_id,
                severity="warning",
                event_type="job_retry_scheduled",
                message=f"Transient error ({error_code}); retrying in {delay}s",
                detail={"attempt": job.attempt, "max_attempts": job.max_attempts},
                commit=True,
            )
            return "requeued_retry"

        final_state = "dead_letter" if job.attempt >= job.max_attempts else "failed"
        if final_state == "dead_letter":
            JOB_DEAD_LETTER_TOTAL.labels(job_type=job.job_type).inc()

        complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id=worker_id,
            lease_epoch=job.lease_epoch,
            final_state=final_state,
            error_code=error_code,
            error_message=error_message,
        )
        if job.deployment_id is not None:
            dep = session.get(Deployment, job.deployment_id)
            if dep is not None and dep.status in ("queued", "validating", "deploying", "verifying"):
                dep.status = "failed"
                dep.error_code = error_code
                dep.error_reason = error_message
                dep.finished_at = datetime.now(UTC)
            env = session.get(Environment, job.environment_id)
            if env is not None and job.generation == env.desired_generation:
                env.observed_status = "degraded"
        record_deployment_event(
            session,
            environment_id=job.environment_id,
            deployment_id=job.deployment_id,
            severity="error",
            event_type=f"job_{final_state}",
            message=f"Job ended as {final_state}: {error_message}",
            detail={"error_code": error_code, "attempt": job.attempt},
            commit=True,
        )
        return final_state
