"""Bounded Prometheus HTTP query helper for dashboard summary cards.

Returns explicit 'unavailable' markers when Prometheus is unreachable — never fabricates values.
"""

from __future__ import annotations

from typing import Any

import httpx


def query_instant_metric(
    base_url: str,
    promql: str,
    *,
    timeout_seconds: float = 3.0,
) -> float | None:
    try:
        response = httpx.get(
            f"{base_url.rstrip('/')}/api/v1/query",
            params={"query": promql},
            timeout=timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return None

    results = payload.get("data", {}).get("result", [])
    if not results:
        return None
    raw_value = results[0].get("value", [None, None])[1]
    try:
        return float(raw_value)
    except (TypeError, ValueError):
        return None


def fetch_environment_metrics_summary(
    base_url: str,
    namespace: str,
    *,
    timeout_seconds: float = 3.0,
) -> dict[str, Any]:
    cpu_cores = query_instant_metric(
        base_url,
        f'sum(rate(container_cpu_usage_seconds_total{{namespace="{namespace}",container="app"}}[2m]))',
        timeout_seconds=timeout_seconds,
    )
    memory_bytes = query_instant_metric(
        base_url,
        f'sum(container_memory_working_set_bytes{{namespace="{namespace}",container="app"}})',
        timeout_seconds=timeout_seconds,
    )
    rps = query_instant_metric(
        base_url,
        f'sum(rate(traefik_service_requests_total{{service=~".*{namespace}.*"}}[2m]))',
        timeout_seconds=timeout_seconds,
    )
    error_rate = query_instant_metric(
        base_url,
        (
            f'sum(rate(traefik_service_requests_total{{service=~".*{namespace}.*",code=~"5.."}}[2m]))'
            f' / clamp_min(sum(rate(traefik_service_requests_total{{service=~".*{namespace}.*"}}[2m])), 0.001)'
        ),
        timeout_seconds=timeout_seconds,
    )
    restarts = query_instant_metric(
        base_url,
        f'sum(kube_pod_container_status_restarts_total{{namespace="{namespace}"}})',
        timeout_seconds=timeout_seconds,
    )

    is_available = any(
        value is not None for value in (cpu_cores, memory_bytes, rps, error_rate, restarts)
    )
    return {
        "status": "ok" if is_available else "unavailable",
        "namespace": namespace,
        "cpu_millicores": round(cpu_cores * 1000, 1) if cpu_cores is not None else None,
        "memory_mib": round(memory_bytes / (1024 * 1024), 2) if memory_bytes is not None else None,
        "requests_per_second": round(rps, 3) if rps is not None else None,
        "http_5xx_ratio": round(error_rate, 4) if error_rate is not None else None,
        "pod_restarts": int(restarts) if restarts is not None else None,
    }

