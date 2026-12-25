"""Bounded Prometheus HTTP query helper for dashboard summary cards.

Returns explicit 'unavailable' markers when Prometheus is unreachable — never fabricates values.
"""

from __future__ import annotations

import time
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


def query_range_metric(
    base_url: str,
    promql: str,
    *,
    window_seconds: int = 1800,
    step_seconds: int = 120,
    timeout_seconds: float = 3.0,
    now_timestamp: int | None = None,
) -> list[tuple[int, float]]:
    end_ts = int(time.time()) if now_timestamp is None else int(now_timestamp)
    start_ts = max(0, end_ts - window_seconds)
    try:
        response = httpx.get(
            f"{base_url.rstrip('/')}/api/v1/query_range",
            params={
                "query": promql,
                "start": str(start_ts),
                "end": str(end_ts),
                "step": str(step_seconds),
            },
            timeout=timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return []

    results = payload.get("data", {}).get("result", [])
    if not results:
        return []

    points: list[tuple[int, float]] = []
    for raw_pair in results[0].get("values", []):
        if not isinstance(raw_pair, list) or len(raw_pair) != 2:
            continue
        try:
            points.append((int(float(raw_pair[0])), float(raw_pair[1])))
        except (TypeError, ValueError):
            continue
    return points


def fetch_environment_memory_history(
    base_url: str,
    namespace: str,
    *,
    window_seconds: int = 1800,
    step_seconds: int = 120,
    timeout_seconds: float = 3.0,
    now_timestamp: int | None = None,
) -> dict[str, Any]:
    raw_points = query_range_metric(
        base_url,
        (
            f'sum(container_memory_working_set_bytes{{namespace="{namespace}",container="app"}})'
            " / 1048576"
        ),
        window_seconds=window_seconds,
        step_seconds=step_seconds,
        timeout_seconds=timeout_seconds,
        now_timestamp=now_timestamp,
    )
    return {
        "status": "ok" if raw_points else "unavailable",
        "namespace": namespace,
        "window_seconds": window_seconds,
        "step_seconds": step_seconds,
        "points": [
            {"timestamp": ts, "memory_mib": round(val, 2)} for ts, val in raw_points
        ],
    }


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

