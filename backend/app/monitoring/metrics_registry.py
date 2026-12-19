"""Low-cardinality Prometheus metrics registry for GhostShip API and worker."""

from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

JOBS_QUEUED = Gauge(
    "ghostship_jobs_queued",
    "Current count of queued jobs by job type",
    labelnames=("job_type",),
)
JOBS_RUNNING = Gauge(
    "ghostship_jobs_running",
    "Current count of running jobs",
)
JOB_CLAIMS_TOTAL = Counter(
    "ghostship_job_claims_total",
    "Total number of job claims by workers",
    labelnames=("job_type",),
)
JOB_RETRIES_TOTAL = Counter(
    "ghostship_job_retries_total",
    "Total number of retried jobs by job type and error code",
    labelnames=("job_type", "reason"),
)
JOB_DEAD_LETTER_TOTAL = Counter(
    "ghostship_job_dead_letter_total",
    "Total number of jobs moved to dead_letter state",
    labelnames=("job_type",),
)
DEPLOY_DURATION_SECONDS = Histogram(
    "ghostship_deploy_duration_seconds",
    "Deployment execution duration from worker start to terminal outcome",
    labelnames=("outcome",),
    buckets=(1, 2, 5, 10, 20, 30, 45, 60, 90, 120),
)
ROLLBACKS_TOTAL = Counter(
    "ghostship_rollbacks_total",
    "Total rollbacks by trigger (auto|manual) and outcome (rolled_back|rollback_failed)",
    labelnames=("trigger", "outcome"),
)
RECONCILE_MISMATCHES_TOTAL = Counter(
    "ghostship_reconcile_mismatches_total",
    "Total desired-vs-actual mismatches detected by the reconciler",
    labelnames=("kind",),
)
WAKE_DURATION_SECONDS = Histogram(
    "ghostship_wake_duration_seconds",
    "Ghost Mode wake duration from wake job start until ready endpoints confirmed",
    buckets=(0.5, 1, 2, 5, 10, 15, 20, 30, 60),
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST

