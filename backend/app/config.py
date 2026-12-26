"""Centralized tunable configuration for GhostShip API, worker, and reconciler.

All timeouts, leases, retry caps, quotas, and thresholds live here so behavior
is easy to inspect and tune without hunting for magic numbers.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ProbeTimings(BaseModel):
    startup_period_seconds: int = Field(default=2, ge=1)
    startup_failure_threshold: int = Field(default=15, ge=1)
    readiness_initial_delay_seconds: int = Field(default=1, ge=1)
    readiness_period_seconds: int = Field(default=2, ge=1)
    readiness_timeout_seconds: int = Field(default=2, ge=1)
    readiness_failure_threshold: int = Field(default=3, ge=1)
    liveness_initial_delay_seconds: int = Field(default=5, ge=1)
    liveness_period_seconds: int = Field(default=10, ge=1)
    liveness_timeout_seconds: int = Field(default=2, ge=1)
    liveness_failure_threshold: int = Field(default=3, ge=1)
    startup_timeout_seconds: int = Field(default=1, ge=1)


class GhostShipSettings(BaseSettings, ProbeTimings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Runtime identity
    environment: str = "local"
    service_name: str = "ghostship"
    log_level: str = "INFO"

    # PostgreSQL (control plane + durable job queue)
    database_url: str = (
        "postgresql+psycopg://ghostship:ghostship_local_dev@127.0.0.1:5433/ghostship"
    )

    # Auth & secrets encryption (D20)
    session_signing_key: str = "local-dev-session-signing-key-change-in-production"
    session_cookie_name: str = "ghostship_session"
    session_cookie_secure: bool = False
    session_ttl_seconds: int = 86_400
    secrets_master_key: str = ""
    env_import_max_bytes: int = 65536
    env_import_max_keys: int = 256
    network_max_callers: int = 16
    operator_email: str = "user"
    operator_password: str = "pass1234"

    # Internal gateway -> API authentication (M9)
    internal_api_token: str = "local-dev-internal-token-change-in-production"

    # GitHub integration (M3, D09 Option A)
    github_webhook_secret: str = ""
    github_callback_secret: str = ""
    github_api_token: str = ""
    github_api_base_url: str = "https://api.github.com"

    # Kubernetes & routing
    kubeconfig_path: str = ""
    kube_context: str = ""
    ghostship_base_domain: str = "localtest.me"
    ghostship_public_port: int = 8080
    ingress_class_name: str = "traefik"
    wake_gateway_service_name: str = "wake-gateway"
    wake_gateway_namespace: str = "gs-platform"
    wake_gateway_port: int = 8090

    # Cluster capacity budget (F2 admission — tuned for 7.7 GiB dev laptop)
    ghostship_cluster_cpu_millicores: int = 3000
    ghostship_cluster_memory_mib: int = 3584
    ghostship_platform_reserve_cpu_millicores: int = 500
    ghostship_platform_reserve_memory_mib: int = 1024

    # Default app resource bounds
    default_cpu_request_millicores: int = 100
    default_cpu_limit_millicores: int = 500
    default_memory_request_mib: int = 64
    default_memory_limit_mib: int = 256
    max_replicas_cap: int = 10

    # Centralized default timings & limits (D17)
    job_lease_seconds: int = Field(default=30, ge=5)
    job_heartbeat_seconds: int = Field(default=10, ge=1)
    job_max_attempts: int = Field(default=3, ge=1)
    job_retry_base_seconds: float = Field(default=2.0, gt=0.0)
    job_retry_max_seconds: float = Field(default=30.0, gt=0.0)
    job_poll_interval_seconds: float = Field(default=1.0, gt=0.05)

    rollout_timeout_max_seconds: int = Field(default=900, ge=10)
    rollout_timeout_seconds: int = Field(default=90, ge=10)
    rollout_poll_interval_seconds: float = Field(default=2.0, gt=0.2)
    reconcile_interval_seconds: int = Field(default=30, ge=5)
    lease_sweep_interval_seconds: int = Field(default=5, ge=1)

    preview_max_per_project: int = Field(default=2, ge=1)
    idle_hibernate_threshold_seconds: int = Field(default=1800, ge=10)
    metrics_stale_after_seconds: int = Field(default=120, ge=10)

    # Observability & streaming
    prometheus_base_url: str = "http://127.0.0.1:9090"
    prometheus_timeout_seconds: float = 3.0
    sse_heartbeat_seconds: float = 10.0
    sse_max_stream_seconds: int = 300
    pod_log_default_tail_lines: int = 200
    pod_log_max_tail_lines: int = 1000

    # External HTTP timeouts
    github_api_timeout_seconds: float = 10.0
    kubernetes_request_timeout_seconds: int = 15

    # Allowlisted container registry prefix (trusted workloads only)
    allowed_registry_prefixes: tuple[str, ...] = (
        "ghcr.io/",
        "ghostship-demo-http",
        "localhost/",
    )


@lru_cache(maxsize=1)
def get_settings() -> GhostShipSettings:
    settings = GhostShipSettings()
    if settings.environment.lower() in {"production", "prod"}:
        for name in ("operator_password", "internal_api_token", "session_signing_key", "database_url", "secrets_master_key"):
            value = getattr(settings, name)
            if not value or value == GhostShipSettings.model_fields[name].default:
                raise RuntimeError(f"Configure a private {name} for production")
        if len(settings.operator_password) < 12 or min(len(settings.session_signing_key), len(settings.internal_api_token)) < 32:
            raise RuntimeError("Production credentials are too short")
        settings.session_cookie_secure = True
    return settings

