"""Standalone GhostShip deployment worker process (`python -m app.worker`).

Run multiple processes against the same PostgreSQL database and Kubernetes API
to scale horizontally across processes or instances (ADR 001).
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import uuid

from prometheus_client import start_http_server
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db.database import get_session_factory
from app.db.models import Job
from app.hibernation.idle_watcher import scan_and_enqueue_idle_hibernations
from app.jobs.job_queue import claim_next_queued_deployment_job, sweep_expired_job_leases
from app.logging_config import configure_structured_logging
from app.monitoring.metrics_registry import JOBS_QUEUED, JOBS_RUNNING
from app.orchestrator.deployment_worker import process_claimed_job
from app.orchestrator.kubernetes_client import KubernetesClientAdapter
from app.reconciliation.state_reconciler import reconcile_all_environments

logger = logging.getLogger(__name__)


def refresh_queue_depth_metrics() -> None:
    session_factory = get_session_factory()
    with session_factory() as session:
        queued_rows = session.execute(
            select(Job.job_type, func.count(Job.id))
            .where(Job.state == "queued")
            .group_by(Job.job_type)
        ).all()
        for job_type, count in queued_rows:
            JOBS_QUEUED.labels(job_type=job_type).set(int(count))
        running_count = session.execute(
            select(func.count(Job.id)).where(Job.state == "running")
        ).scalar_one()
        JOBS_RUNNING.set(int(running_count or 0))


def run_worker_forever() -> None:
    settings = get_settings()
    configure_structured_logging(settings.log_level)

    worker_id = os.getenv(
        "WORKER_ID", f"{socket.gethostname()}-{os.getpid()}-{str(uuid.uuid4())[:8]}"
    )
    metrics_port = int(os.getenv("WORKER_METRICS_PORT", "0"))
    if metrics_port > 0:
        start_http_server(metrics_port)

    k8s_client = KubernetesClientAdapter(
        kubeconfig_path=settings.kubeconfig_path,
        kube_context=settings.kube_context,
    )
    session_factory = get_session_factory()
    stop_event = threading.Event()

    def handle_signal(signum: int, _frame: object) -> None:
        logger.info(
            "Worker shutdown requested",
            extra={"worker_id": worker_id, "detail": {"signal": signum}},
        )
        stop_event.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    last_sweep = 0.0
    last_reconcile = 0.0
    logger.info("GhostShip worker started", extra={"worker_id": worker_id})

    while not stop_event.is_set():
        now_mono = time.monotonic()

        if (now_mono - last_sweep) >= settings.lease_sweep_interval_seconds:
            last_sweep = now_mono
            try:
                with session_factory() as session:
                    requeued, dead_lettered = sweep_expired_job_leases(
                        session,
                        base_retry_seconds=settings.job_retry_base_seconds,
                        max_retry_seconds=settings.job_retry_max_seconds,
                    )
                if requeued or dead_lettered:
                    logger.info(
                        "Lease sweep completed",
                        extra={
                            "worker_id": worker_id,
                            "detail": {"requeued": requeued, "dead_lettered": dead_lettered},
                        },
                    )
                refresh_queue_depth_metrics()
            except Exception as error:
                logger.exception(
                    "Lease sweep failed",
                    extra={"worker_id": worker_id, "detail": {"error": str(error)}},
                )

        if (now_mono - last_reconcile) >= settings.reconcile_interval_seconds:
            last_reconcile = now_mono
            try:
                with session_factory() as session:
                    reconcile_all_environments(session, k8s_client, settings)
                    scan_and_enqueue_idle_hibernations(session, settings)
            except Exception as error:
                logger.exception(
                    "Reconcile/idle scan failed",
                    extra={"worker_id": worker_id, "detail": {"error": str(error)}},
                )

        try:
            with session_factory() as session:
                job = claim_next_queued_deployment_job(
                    session,
                    worker_id=worker_id,
                    lease_seconds=settings.job_lease_seconds,
                )

            if job is None:
                stop_event.wait(settings.job_poll_interval_seconds)
                continue

            outcome = process_claimed_job(
                job,
                worker_id=worker_id,
                k8s_client=k8s_client,
                settings=settings,
            )
        except OperationalError:
            logger.warning("Database unavailable, retrying after poll interval", extra={"worker_id": worker_id})
            stop_event.wait(settings.job_poll_interval_seconds)
            continue
        logger.info(
            "Processed job",
            extra={
                "worker_id": worker_id,
                "job_id": str(job.id),
                "deployment_id": str(job.deployment_id) if job.deployment_id else None,
                "environment_id": str(job.environment_id),
                "generation": job.generation,
                "lease_epoch": job.lease_epoch,
                "detail": {"job_type": job.job_type, "outcome": outcome},
            },
        )


if __name__ == "__main__":
    run_worker_forever()

