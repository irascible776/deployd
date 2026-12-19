"""Run a full live end-to-end GhostShip journey against the k3d cluster + observability stack.

Drives traffic through:
  Next.js proxy (:3000) -> ghostship-api (gs-platform) -> PostgreSQL -> ghostship-worker
  -> Kubernetes RollingUpdate + Traefik Ingress -> live Prometheus + kube-state-metrics + cAdvisor

Leaves the `live-demo` project active so operators (or browser verification) can inspect
live metrics in Next.js (:3000) and Grafana (grafana.localtest.me:8080).
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

DEMO_IMAGE_REF = (
    "ghostship-demo-http@sha256:7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6"
)
UI_BASE_URL = os.getenv("GHOSTSHIP_UI_URL", "http://127.0.0.1:3000")
TRAEFIK_BASE_URL = os.getenv("GHOSTSHIP_TRAEFIK_URL", "http://127.0.0.1:8080")
PROMETHEUS_HOST = "prometheus.localtest.me"
OPERATOR_EMAIL = os.getenv("OPERATOR_EMAIL", "operator@localhost")
OPERATOR_PASSWORD = os.getenv("OPERATOR_PASSWORD", "ghostship_local_admin")
SECRET_CANARY_VALUE = "ghostship-live-secret-do-not-leak"
OUTPUT_DIR = (
    Path(__file__).resolve().parent.parent
    / "docs"
    / "benchmarks"
    / "2026-12-19_live_full_stack"
)


def wait_for_deployment_terminal_state(
    client: httpx.Client,
    deployment_id: str,
    timeout_seconds: float = 90.0,
) -> tuple[dict[str, Any], float]:
    started_at = time.monotonic()
    deadline = started_at + timeout_seconds
    terminal_states = {"active", "failed", "rolled_back", "rollback_failed", "superseded"}
    last_payload: dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/deployments/{deployment_id}")
        resp.raise_for_status()
        last_payload = resp.json()
        if last_payload.get("status") in terminal_states:
            return last_payload, round(time.monotonic() - started_at, 2)
        time.sleep(0.75)
    raise TimeoutError(
        f"Deployment {deployment_id} did not reach terminal state within {timeout_seconds}s; "
        f"last status={last_payload.get('status')}"
    )


def send_traffic_batch(
    hostname: str,
    *,
    version_requests: int,
    cpu_requests: int,
    cpu_burn_ms: int = 35,
) -> dict[str, Any]:
    counts: dict[str, int] = {"ok_200": 0, "non_200": 0, "errors": 0}
    versions_seen: dict[str, int] = {}
    latencies_ms: list[float] = []

    with httpx.Client(base_url=TRAEFIK_BASE_URL, timeout=10.0) as traffic_client:
        headers = {"Host": hostname}
        for _ in range(version_requests):
            t0 = time.monotonic()
            try:
                resp = traffic_client.get("/version", headers=headers)
                latencies_ms.append((time.monotonic() - t0) * 1000.0)
                if resp.status_code == 200:
                    counts["ok_200"] += 1
                    ver = str(resp.json().get("version", "unknown"))
                    versions_seen[ver] = versions_seen.get(ver, 0) + 1
                else:
                    counts["non_200"] += 1
            except httpx.HTTPError:
                counts["errors"] += 1
            time.sleep(0.05)

        for _ in range(cpu_requests):
            t0 = time.monotonic()
            try:
                resp = traffic_client.get(f"/cpu?ms={cpu_burn_ms}", headers=headers)
                latencies_ms.append((time.monotonic() - t0) * 1000.0)
                if resp.status_code == 200:
                    counts["ok_200"] += 1
                    ver = str(resp.json().get("version", "unknown"))
                    versions_seen[ver] = versions_seen.get(ver, 0) + 1
                else:
                    counts["non_200"] += 1
            except httpx.HTTPError:
                counts["errors"] += 1
            time.sleep(0.05)

    latencies_ms.sort()
    p50 = round(latencies_ms[len(latencies_ms) // 2], 2) if latencies_ms else None
    p95 = round(latencies_ms[int(len(latencies_ms) * 0.95) - 1], 2) if latencies_ms else None
    return {
        "counts": counts,
        "versions_seen": versions_seen,
        "latency_p50_ms": p50,
        "latency_p95_ms": p95,
    }


def query_prometheus(promql: str) -> dict[str, Any]:
    with httpx.Client(base_url=TRAEFIK_BASE_URL, timeout=10.0) as prom_client:
        resp = prom_client.get(
            "/api/v1/query",
            params={"query": promql},
            headers={"Host": PROMETHEUS_HOST},
        )
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("data", {})


def fetch_prometheus_targets() -> list[dict[str, Any]]:
    with httpx.Client(base_url=TRAEFIK_BASE_URL, timeout=10.0) as prom_client:
        resp = prom_client.get("/api/v1/targets", headers={"Host": PROMETHEUS_HOST})
        resp.raise_for_status()
        active = resp.json().get("data", {}).get("activeTargets", [])
        return [
            {
                "job": t["labels"].get("job"),
                "health": t.get("health"),
                "scrape_url": t.get("scrapeUrl"),
                "last_error": t.get("lastError", ""),
                "last_scrape": t.get("lastScrape"),
            }
            for t in active
        ]


def run_kubectl_text(args: list[str]) -> str:
    result = subprocess.run(
        ["kubectl", *args],
        check=False,
        capture_output=True,
        text=True,
    )
    return (result.stdout or result.stderr).strip()


def run_live_journey() -> dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "ui_base_url": UI_BASE_URL,
        "traefik_base_url": TRAEFIK_BASE_URL,
        "image_ref": DEMO_IMAGE_REF,
    }

    with httpx.Client(base_url=UI_BASE_URL, timeout=20.0) as client:
        # 1. Authenticate through the Next.js proxy (verifies same-origin cookie rewrite)
        login_resp = client.post(
            "/api/v1/auth/login",
            json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
        )
        login_resp.raise_for_status()
        me_resp = client.get("/api/v1/auth/me")
        me_resp.raise_for_status()
        report["auth_via_nextjs_proxy"] = {"status": "ok", "user": me_resp.json()}

        # 2. Reuse or create `live-demo` project
        existing_projects = client.get("/api/v1/projects").json()
        project = next((p for p in existing_projects if p["slug"] == "live-demo"), None)
        if project is None:
            create_resp = client.post(
                "/api/v1/projects",
                json={
                    "slug": "live-demo",
                    "allowed_image_prefix": "ghostship-demo-http",
                    "default_port": 8000,
                    "ready_path": "/readyz",
                    "health_path": "/healthz",
                },
            )
            create_resp.raise_for_status()
            project = create_resp.json()
        project_id = project["id"]
        envs = client.get(f"/api/v1/projects/{project_id}/environments").json()
        prod_env = next(e for e in envs if e["kind"] == "production")
        env_id = prod_env["id"]
        namespace = prod_env["namespace"]
        hostname = prod_env["hostname"]
        report["project_id"] = project_id
        report["environment_id"] = env_id
        report["namespace"] = namespace
        report["hostname"] = hostname

        # 3. Set config var + encrypted secret canary, verify API masks secret
        client.post(
            f"/api/v1/environments/{env_id}/variables",
            json={"key": "APP_VERSION", "value": "v1", "kind": "config"},
        ).raise_for_status()
        client.post(
            f"/api/v1/environments/{env_id}/variables",
            json={"key": "LIVE_API_KEY", "value": SECRET_CANARY_VALUE, "kind": "secret"},
        ).raise_for_status()
        vars_payload = client.get(f"/api/v1/environments/{env_id}/variables").json()
        secret_entry = next(v for v in vars_payload if v["key"] == "LIVE_API_KEY")
        assert SECRET_CANARY_VALUE not in json.dumps(vars_payload), "Secret leaked via /variables!"
        report["secret_masking_check"] = {
            "passed": True,
            "returned_kind": secret_entry.get("kind"),
            "masked_value_present": secret_entry.get("value") != SECRET_CANARY_VALUE,
        }

        # 4. Deploy v1 through the live in-cluster ghostship-worker
        dep_v1_resp = client.post(
            f"/api/v1/environments/{env_id}/deploy",
            json={
                "image_ref": DEMO_IMAGE_REF,
                "idempotency_key": f"live-stack-v1-{int(time.time())}",
                "config_overrides": {"APP_VERSION": "v1"},
            },
        )
        dep_v1_resp.raise_for_status()
        dep_v1_id = dep_v1_resp.json()["deployment_id"]
        dep_v1_final, dep_v1_seconds = wait_for_deployment_terminal_state(client, dep_v1_id)
        report["deploy_v1"] = {
            "deployment_id": dep_v1_id,
            "status": dep_v1_final["status"],
            "duration_seconds": dep_v1_seconds,
        }
        assert dep_v1_final["status"] == "active", f"v1 deploy failed: {dep_v1_final}"

        # 5. Send v1 traffic burst (generates Traefik + cAdvisor samples)
        report["traffic_v1"] = send_traffic_batch(
            hostname, version_requests=60, cpu_requests=40, cpu_burn_ms=35
        )
        assert report["traffic_v1"]["versions_seen"].get("v1", 0) > 0, "Expected v1 responses!"

        # 6. Roll out v2 while sending continuous HTTP traffic
        stop_probe = threading.Event()
        rollout_probe: dict[str, Any] = {
            "ok_200": 0,
            "non_200": 0,
            "errors": 0,
            "versions_seen": {},
        }

        def probe_during_rollout() -> None:
            with httpx.Client(base_url=TRAEFIK_BASE_URL, timeout=5.0) as probe_client:
                while not stop_probe.is_set():
                    try:
                        r = probe_client.get("/version", headers={"Host": hostname})
                        if r.status_code == 200:
                            rollout_probe["ok_200"] += 1
                            v = str(r.json().get("version", "unknown"))
                            rollout_probe["versions_seen"][v] = (
                                rollout_probe["versions_seen"].get(v, 0) + 1
                            )
                        else:
                            rollout_probe["non_200"] += 1
                    except httpx.HTTPError:
                        rollout_probe["errors"] += 1
                    time.sleep(0.1)

        probe_thread = threading.Thread(target=probe_during_rollout, daemon=True)
        probe_thread.start()
        try:
            client.post(
                f"/api/v1/environments/{env_id}/variables",
                json={"key": "APP_VERSION", "value": "v2", "kind": "config"},
            ).raise_for_status()
            dep_v2_resp = client.post(
                f"/api/v1/environments/{env_id}/deploy",
                json={
                    "image_ref": DEMO_IMAGE_REF,
                    "idempotency_key": f"live-stack-v2-{int(time.time())}",
                    "config_overrides": {"APP_VERSION": "v2"},
                },
            )
            dep_v2_resp.raise_for_status()
            dep_v2_id = dep_v2_resp.json()["deployment_id"]
            dep_v2_final, dep_v2_seconds = wait_for_deployment_terminal_state(client, dep_v2_id)
        finally:
            stop_probe.set()
            probe_thread.join(timeout=5.0)

        total_probe = rollout_probe["ok_200"] + rollout_probe["non_200"] + rollout_probe["errors"]
        rollout_probe["availability_percent"] = (
            round((rollout_probe["ok_200"] / total_probe) * 100.0, 2) if total_probe else None
        )
        report["deploy_v2"] = {
            "deployment_id": dep_v2_id,
            "status": dep_v2_final["status"],
            "duration_seconds": dep_v2_seconds,
            "live_probe": rollout_probe,
        }
        assert dep_v2_final["status"] == "active", f"v2 deploy failed: {dep_v2_final}"

        # 7. Send v2 traffic burst + wait >2 Prometheus scrape cycles (35s)
        report["traffic_v2"] = send_traffic_batch(
            hostname, version_requests=60, cpu_requests=40, cpu_burn_ms=35
        )
        time.sleep(35.0)

        # 8. Query live GhostShip /metrics endpoint (backed by in-cluster Prometheus)
        env_metrics = client.get(f"/api/v1/environments/{env_id}/metrics").json()
        report["api_environment_metrics"] = env_metrics

        # 9. Verify persisted deployment events, live pod logs (no secret leak), and jobs
        events_v2 = client.get(f"/api/v1/deployments/{dep_v2_id}/events").json()
        logs_payload = client.get(f"/api/v1/environments/{env_id}/logs", params={"tail": 30}).json()
        assert SECRET_CANARY_VALUE not in json.dumps(events_v2), "Secret leaked in events!"
        assert SECRET_CANARY_VALUE not in json.dumps(logs_payload), "Secret leaked in pod logs!"
        jobs_payload = client.get("/api/v1/jobs", params={"limit": 20}).json()
        report["events_v2_count"] = len(events_v2)
        report["events_v2_types"] = [e["event_type"] for e in events_v2]
        report["logs_check"] = {
            "selected_pod": logs_payload.get("selected_pod"),
            "line_count": len(logs_payload.get("lines", [])),
            "sample_last_line": logs_payload["lines"][-1] if logs_payload.get("lines") else None,
            "secret_absent": True,
        }
        report["jobs_recent_count"] = len(jobs_payload)

        # 10. Verify Prometheus targets & run all dashboard PromQL queries
        report["prometheus_targets"] = fetch_prometheus_targets()
        promql_queries = {
            "ghostship_jobs_queued": "sum(ghostship_jobs_queued)",
            "ghostship_jobs_running": "sum(ghostship_jobs_running)",
            "ghostship_deploy_duration_p95_s": (
                "histogram_quantile(0.95, sum(rate(ghostship_deploy_duration_seconds_bucket[10m])) by (le, outcome))"
            ),
            "ghostship_deploy_duration_count": "sum(ghostship_deploy_duration_seconds_count) by (outcome)",
            "ghostship_reconcile_mismatches": "sum(ghostship_reconcile_mismatches_total) by (kind)",
            "ghostship_rollbacks_total": "sum(ghostship_rollbacks_total) by (trigger, outcome)",
            "workload_cpu_cores": (
                f'sum(rate(container_cpu_usage_seconds_total{{namespace="{namespace}",container="app"}}[2m])) by (namespace)'
            ),
            "workload_memory_mib": (
                f'sum(container_memory_working_set_bytes{{namespace="{namespace}",container="app"}}) by (namespace) / 1048576'
            ),
            "traefik_rps_by_service": (
                f'sum(rate(traefik_service_requests_total{{service=~".*{namespace}.*"}}[2m])) by (service, code)'
            ),
            "traefik_requests_total": (
                f'sum(traefik_service_requests_total{{service=~".*{namespace}.*"}}) by (service, code)'
            ),
            "kube_pod_restarts": (
                f'sum(kube_pod_container_status_restarts_total{{namespace="{namespace}"}}) by (namespace)'
            ),
            "grafana_dashboard_workload_namespaces": (
                'count by (namespace) (container_memory_working_set_bytes{namespace=~"gs-.*",container="app"})'
            ),
        }
        report["promql_results"] = {
            name: query_prometheus(expr) for name, expr in promql_queries.items()
        }

        # 11. Check Grafana API (provisioned datasource + GhostShip dashboard)
        with httpx.Client(
            base_url=TRAEFIK_BASE_URL,
            timeout=10.0,
            auth=("admin", "ghostship_local"),
        ) as grafana_client:
            ds_resp = grafana_client.get(
                "/api/datasources", headers={"Host": "grafana.localtest.me"}
            )
            dash_resp = grafana_client.get(
                "/api/search",
                params={"query": "GhostShip"},
                headers={"Host": "grafana.localtest.me"},
            )
            report["grafana_check"] = {
                "datasources_status": ds_resp.status_code,
                "datasources": [
                    {"name": d.get("name"), "type": d.get("type"), "url": d.get("url")}
                    for d in (ds_resp.json() if ds_resp.status_code == 200 else [])
                ],
                "dashboards_status": dash_resp.status_code,
                "dashboards": [
                    {"title": d.get("title"), "uid": d.get("uid"), "url": d.get("url")}
                    for d in (dash_resp.json() if dash_resp.status_code == 200 else [])
                ],
            }

        # 12. Snapshot kubectl top pods across namespaces
        report["kubectl_top"] = {
            "gs_platform": run_kubectl_text(["top", "pods", "-n", "gs-platform"]),
            "observability": run_kubectl_text(["top", "pods", "-n", "observability"]),
            "live_demo": run_kubectl_text(["top", "pods", "-n", namespace]),
        }

    out_path = OUTPUT_DIR / "metrics.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    run_live_journey()
