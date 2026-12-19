"""Periodic desired-vs-actual controller loop (F4 + F8).

Never mutates Kubernetes directly alongside workers: always enqueues idempotent jobs
into the shared PostgreSQL queue so environment locking stays centralized.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import GhostShipSettings
from app.db.models import Deployment, Environment, Project, Revision
from app.errors import TransientInfrastructureError
from app.jobs.job_queue import enqueue_job_idempotently
from app.logs.event_stream import record_deployment_event
from app.monitoring.metrics_registry import RECONCILE_MISMATCHES_TOTAL
from app.orchestrator.kubernetes_client import KubernetesClientAdapter
from app.orchestrator.manifest_builder import GENERATION_ANNOTATION, REVISION_ID_ANNOTATION
from app.reconciliation.drift_detector import detect_deployment_drift

logger = logging.getLogger(__name__)


def reconcile_all_environments(
    session: Session,
    k8s_client: KubernetesClientAdapter,
    settings: GhostShipSettings,
) -> dict[str, int]:
    """Run one reconciliation pass across all managed environments."""
    now = datetime.now(UTC)
    summary = {
        "checked": 0,
        "stale": 0,
        "drifted": 0,
        "jobs_enqueued": 0,
        "resumed_verifications": 0,
        "foreign_conflicts": 0,
    }

    environments = session.execute(select(Environment)).scalars().all()
    for env in environments:
        summary["checked"] += 1
        project = session.get(Project, env.project_id)
        if project is None:
            continue

        try:
            observed = k8s_client.observe_deployment_state(env.namespace)
        except TransientInfrastructureError as error:
            env.observation_stale = True
            summary["stale"] += 1
            logger.warning(
                "Kubernetes unavailable while reconciling; marking observation stale",
                extra={"environment_id": str(env.id), "error_code": error.code},
            )
            continue

        env.observation_stale = False
        env.last_observed_at = now

        # Case 1: Tombstoned / deleted environment still has owned K8s resources.
        if env.tombstone or env.desired_state == "deleted":
            if observed.exists:
                _, created = enqueue_job_idempotently(
                    session,
                    environment_id=env.id,
                    job_type="delete",
                    generation=env.desired_generation,
                    idempotency_key=f"reconcile-delete:{env.id}:g{env.desired_generation}",
                    priority=30,
                    max_attempts=settings.job_max_attempts,
                )
                if created:
                    summary["jobs_enqueued"] += 1
                    RECONCILE_MISMATCHES_TOTAL.labels(kind="orphan_cleanup").inc()
                    record_deployment_event(
                        session,
                        environment_id=env.id,
                        severity="warning",
                        event_type="reconcile_orphan_cleanup",
                        message="Scheduled cleanup for remaining resources on deleted environment",
                    )
            else:
                env.observed_status = "deleted"
                env.drift_summary = []
            continue

        # Case 2: Worker crashed after K8s apply but before DB finalized.
        active_or_desired_rev_id = env.desired_revision_id or env.active_revision_id
        desired_revision = (
            session.get(Revision, active_or_desired_rev_id) if active_or_desired_rev_id else None
        )
        if desired_revision is None:
            continue

        if (
            observed.exists
            and observed.annotations.get(GENERATION_ANNOTATION) == str(env.desired_generation)
            and observed.annotations.get(REVISION_ID_ANNOTATION) == str(desired_revision.id)
            and observed.observed_generation >= observed.metadata_generation
            and observed.updated_replicas
            >= max(1, env.desired_replicas if env.scaling_mode != "hpa" else env.hpa_min_replicas)
            and observed.available_replicas
            >= max(1, env.desired_replicas if env.scaling_mode != "hpa" else env.hpa_min_replicas)
            and observed.total_replicas == observed.updated_replicas
            and observed.unavailable_replicas == 0
            and observed.ready_endpoint_count > 0
            and env.desired_state == "running"
            and env.observed_status in ("updating", "pending", "waking")
        ):
            in_flight_dep = session.execute(
                select(Deployment)
                .where(
                    Deployment.environment_id == env.id,
                    Deployment.generation == env.desired_generation,
                    Deployment.status.in_(("queued", "validating", "deploying", "verifying")),
                )
                .order_by(Deployment.created_at.desc())
            ).scalar_one_or_none()
            if in_flight_dep is not None:
                in_flight_dep.status = "active"
                in_flight_dep.finished_at = now
                desired_revision.known_good = True
                desired_revision.verified_at = now
                env.active_revision_id = desired_revision.id
                env.observed_generation = env.desired_generation
                env.observed_status = "running"
                env.drift_summary = []
                summary["resumed_verifications"] += 1
                RECONCILE_MISMATCHES_TOTAL.labels(kind="crash_recovery").inc()
                record_deployment_event(
                    session,
                    environment_id=env.id,
                    deployment_id=in_flight_dep.id,
                    event_type="reconcile_recovered_active",
                    message=(
                        f"Reconciler observed generation {env.desired_generation} already healthy "
                        "in Kubernetes and finalized DB state"
                    ),
                )
                continue

        # Case 3: Owned-field drift detection (F8).
        drifts = detect_deployment_drift(
            environment_id=str(env.id),
            desired_state=env.desired_state,
            desired_image_ref=desired_revision.image_ref,
            desired_replicas=env.desired_replicas,
            desired_container_port=project.default_port,
            desired_ready_path=project.ready_path,
            desired_cpu_request_millicores=env.cpu_request_millicores,
            desired_cpu_limit_millicores=env.cpu_limit_millicores,
            desired_memory_request_mib=env.memory_request_mib,
            desired_memory_limit_mib=env.memory_limit_mib,
            scaling_mode=env.scaling_mode,
            observed=observed,
        )
        env.drift_summary = [item.to_dict() for item in drifts]
        if not drifts:
            continue

        summary["drifted"] += 1
        has_foreign_conflict = any(item.field == "ownership_labels" for item in drifts)
        if has_foreign_conflict:
            summary["foreign_conflicts"] += 1
            RECONCILE_MISMATCHES_TOTAL.labels(kind="foreign_conflict").inc()
            record_deployment_event(
                session,
                environment_id=env.id,
                severity="error",
                event_type="foreign_resource_conflict",
                message="Unlabeled foreign Kubernetes resource conflicts with managed environment",
                detail={"drifts": env.drift_summary},
            )
            continue

        RECONCILE_MISMATCHES_TOTAL.labels(kind="drift").inc()
        record_deployment_event(
            session,
            environment_id=env.id,
            severity="warning",
            event_type="drift_detected",
            message=f"Detected {len(drifts)} drifted field(s) on managed Deployment",
            detail={"drifts": env.drift_summary},
        )

        if env.auto_repair_drift and env.desired_state in ("running", "stopped", "sleeping"):
            # Include sorted field names so distinct drift types generate repair jobs once.
            drift_fingerprint = "-".join(sorted(item.field for item in drifts))
            job_type = "deploy" if env.desired_state == "running" else "scale"
            _, created = enqueue_job_idempotently(
                session,
                environment_id=env.id,
                job_type=job_type,
                generation=env.desired_generation,
                idempotency_key=(
                    f"reconcile-repair:{env.id}:g{env.desired_generation}:{drift_fingerprint}"
                ),
                priority=5,
                max_attempts=settings.job_max_attempts,
                payload={"revision_id": str(desired_revision.id), "reason": "drift_repair"},
            )
            if created:
                summary["jobs_enqueued"] += 1

    session.commit()
    return summary
