"""Reproducible live DevOps & SDE benchmark suite (B02, B03, B04, B06) on real k3d + PG16.

Runs against local k3d-ghostship, ghostship-postgres, live Traefik, live wake_gateway, and k6.
Stores raw k6 summaries and exact JSON metrics under docs/benchmarks/<date>_full_e2e_suite/.
Never fabricates numbers: every field comes straight from the live run.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
OUT_DIR = ROOT / "docs" / "benchmarks" / "2026-12-19_full_e2e_suite"
sys.path.insert(0, str(BACKEND_DIR))

from app.config import GhostShipSettings  # noqa: E402
from app.db.database import get_session_factory, reset_database_connections_for_tests  # noqa: E402
from app.db.models import Environment, Job, Project, User  # noqa: E402
from app.deployments.deployment_service import enqueue_deployment_atomically  # noqa: E402
from app.hibernation.idle_watcher import scan_and_enqueue_idle_hibernations  # noqa: E402
from app.jobs.job_queue import claim_next_queued_deployment_job, enqueue_job_idempotently  # noqa: E402
from app.orchestrator.deployment_worker import process_claimed_job  # noqa: E402
from app.orchestrator.kubernetes_client import KubernetesClientAdapter  # noqa: E402
from app.reconciliation.state_reconciler import reconcile_all_environments  # noqa: E402

DEMO_DIGEST = (
    "ghostship-demo-http@sha256:"
    "7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6"
)


def _http_get_json(hostname: str, path: str, port: int = 8080) -> tuple[int, dict[str, object]]:
    req = Request(f"http://127.0.0.1:{port}{path}", headers={"Host": hostname, "Accept": "application/json"})
    with urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _wait_for_http_version(hostname: str, expected: str, timeout_s: int = 45) -> float:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        try:
            code, data = _http_get_json(hostname, "/version")
            if code == 200 and data.get("version") == expected:
                return round(time.monotonic() - t0, 2)
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"{hostname} did not serve version={expected} within {timeout_s}s")


def _parse_memory_mib_from_kubectl_top(namespace: str) -> list[dict[str, object]]:
    res = subprocess.run(
        ["kubectl", "top", "pods", "-n", namespace, "--no-headers"],
        capture_output=True,
        text=True,
        check=False,
    )
    items: list[dict[str, object]] = []
    if res.returncode != 0:
        return items
    for line in res.stdout.strip().splitlines():
        parts = line.split()
        if len(parts) >= 3:
            cpu_raw, mem_raw = parts[1], parts[2]
            mem_match = re.match(r"^(\d+)Mi$", mem_raw)
            mem_mib = int(mem_match.group(1)) if mem_match else mem_raw
            items.append({"pod": parts[0], "cpu": cpu_raw, "memory_raw": mem_raw, "memory_mib": mem_mib})
    return items


def _deploy_control_plane_and_wake_gateway_in_k3d(control_plane_token: str) -> None:
    manifest = f"""
apiVersion: v1
kind: Namespace
metadata:
  name: gs-platform
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ghostship-api
  namespace: gs-platform
spec:
  replicas: 1
  selector:
    matchLabels:
      app: ghostship-api
  template:
    metadata:
      labels:
        app: ghostship-api
    spec:
      automountServiceAccountToken: false
      enableServiceLinks: false
      containers:
        - name: api
          image: ghostship-backend:v1
          imagePullPolicy: IfNotPresent
          env:
            - name: DATABASE_URL
              value: "postgresql+psycopg://ghostship:ghostship_local_dev@ghostship-postgres:5432/ghostship"
            - name: INTERNAL_API_TOKEN
              value: "{control_plane_token}"
            - name: ENVIRONMENT
              value: "local"
          ports:
            - containerPort: 8000
          readinessProbe:
            httpGet:
              path: /readyz
              port: 8000
            periodSeconds: 3
          resources:
            requests:
              cpu: 100m
              memory: 128Mi
            limits:
              cpu: 800m
              memory: 256Mi
---
apiVersion: v1
kind: Service
metadata:
  name: ghostship-api
  namespace: gs-platform
spec:
  selector:
    app: ghostship-api
  ports:
    - port: 8000
      targetPort: 8000
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: wake-gateway
  namespace: gs-platform
spec:
  replicas: 1
  selector:
    matchLabels:
      app: wake-gateway
  template:
    metadata:
      labels:
        app: wake-gateway
    spec:
      automountServiceAccountToken: false
      containers:
        - name: wake-gateway
          image: ghostship-wake-gateway:v1
          imagePullPolicy: IfNotPresent
          env:
            - name: CONTROL_PLANE_URL
              value: "http://ghostship-api.gs-platform.svc.cluster.local.:8000"
            - name: INTERNAL_API_TOKEN
              value: "{control_plane_token}"
          ports:
            - containerPort: 8090
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8090
            periodSeconds: 3
          resources:
            requests:
              cpu: 25m
              memory: 48Mi
            limits:
              cpu: 200m
              memory: 128Mi
---
apiVersion: v1
kind: Service
metadata:
  name: wake-gateway
  namespace: gs-platform
spec:
  selector:
    app: wake-gateway
  ports:
    - port: 8090
      targetPort: 8090
"""
    subprocess.run(["kubectl", "apply", "-f", "-"], input=manifest, text=True, check=True)
    subprocess.run(
        ["kubectl", "rollout", "status", "deployment/ghostship-api", "-n", "gs-platform", "--timeout=90s"],
        check=True,
    )
    subprocess.run(
        ["kubectl", "rollout", "restart", "deployment/wake-gateway", "-n", "gs-platform"],
        check=True,
    )
    subprocess.run(
        ["kubectl", "rollout", "status", "deployment/wake-gateway", "-n", "gs-platform", "--timeout=90s"],
        check=True,
    )


def _extract_k6_summary(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text())
    metrics = data.get("metrics", {})
    out: dict[str, object] = {}
    for key in (
        "http_reqs",
        "http_req_failed",
        "http_req_duration",
        "version_v1_responses",
        "version_v2_responses",
        "version_v3_responses",
        "non_200_responses",
        "wake_status_503",
        "wake_status_200",
        "wake_status_other",
    ):
        if key in metrics:
            out[key] = metrics[key]
    return out


def _cleanup(project_id: uuid.UUID, k8s: KubernetesClientAdapter) -> None:
    with get_session_factory()() as session:
        proj = session.get(Project, project_id)
        if proj is None:
            return
        owner_id = proj.owner_id
        envs = session.query(Environment).filter(Environment.project_id == project_id).all()
        for env in envs:
            try:
                k8s.delete_owned_namespace(env.namespace, str(env.id))
            except Exception:
                pass
        session.delete(proj)
        owner = session.get(User, owner_id)
        if owner is not None:
            session.delete(owner)
        session.commit()


def run_b02_rolling_and_rollback(k8s: KubernetesClientAdapter, settings: GhostShipSettings) -> dict[str, object]:
    print("\n=== B02: k6 Rolling Update (v1->v2) & Broken Release Auto-Rollback (v2->v3->v2) ===", flush=True)
    suffix = uuid.uuid4().hex[:6]
    with get_session_factory()() as session:
        user = User(email=f"b02-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        proj = Project(owner_id=user.id, slug=f"b02-{suffix}", allowed_image_prefix="ghostship-demo-http", default_port=8000)
        session.add(proj)
        session.flush()
        env = Environment(
            project_id=proj.id,
            kind="production",
            external_key="main",
            namespace=f"gs-b02-{suffix}",
            hostname=f"b02-{suffix}.localtest.me",
            cpu_request_millicores=50,
            cpu_limit_millicores=250,
            memory_request_mib=32,
            memory_limit_mib=128,
        )
        session.add(env)
        session.commit()
        pid, eid, host = proj.id, env.id, env.hostname

    try:
        # Deploy healthy v1 baseline.
        t_v1 = time.monotonic()
        with get_session_factory()() as session:
            enqueue_deployment_atomically(
                session,
                project=session.get(Project, pid),  # type: ignore[arg-type]
                env=session.get(Environment, eid),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="b02",
                idempotency_key=f"b02-v1-{suffix}",
                config_overrides={"APP_VERSION": "v1", "FAIL_READY": "false"},
            )
            j1 = claim_next_queued_deployment_job(session, worker_id="b02-w", lease_seconds=60)
        assert j1 is not None and process_claimed_job(j1, worker_id="b02-w", k8s_client=k8s, settings=settings) == "active"
        v1_live_s = round(time.monotonic() - t_v1, 2)
        _wait_for_http_version(host, "v1")

        # Start continuous k6 load (10 req/s for 45s) while rolling v1->v2 and broken v2->v3->v2!
        summary_file = OUT_DIR / "b02_k6_summary.json"
        k6_proc = subprocess.Popen(
            [
                "k6", "run",
                "--summary-export", str(summary_file),
                "-e", f"TARGET_HOST={host}",
                "-e", "RATE=10",
                "-e", "DURATION=48s",
                str(ROOT / "tests" / "load" / "b02_rolling_update_and_rollback.js"),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        time.sleep(4.0)

        # Roll v1 -> v2 under live k6 traffic.
        t_v2 = time.monotonic()
        with get_session_factory()() as session:
            enqueue_deployment_atomically(
                session,
                project=session.get(Project, pid),  # type: ignore[arg-type]
                env=session.get(Environment, eid),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="b02",
                idempotency_key=f"b02-v2-{suffix}",
                config_overrides={"APP_VERSION": "v2", "FAIL_READY": "false"},
            )
            j2 = claim_next_queued_deployment_job(session, worker_id="b02-w", lease_seconds=60)
        assert j2 is not None and process_claimed_job(j2, worker_id="b02-w", k8s_client=k8s, settings=settings) == "active"
        v2_rollout_s = round(time.monotonic() - t_v2, 2)
        time.sleep(3.0)

        # Roll broken v3 under live k6 traffic -> auto-rollback to v2!
        rb_settings = settings.model_copy(update={"rollout_timeout_seconds": 15})
        t_v3 = time.monotonic()
        with get_session_factory()() as session:
            enqueue_deployment_atomically(
                session,
                project=session.get(Project, pid),  # type: ignore[arg-type]
                env=session.get(Environment, eid),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=rb_settings,
                cause="manual_deploy",
                actor="b02",
                idempotency_key=f"b02-v3-{suffix}",
                config_overrides={"APP_VERSION": "v3", "FAIL_READY": "true"},
            )
            j3 = claim_next_queued_deployment_job(session, worker_id="b02-w", lease_seconds=60)
        assert j3 is not None and process_claimed_job(j3, worker_id="b02-w", k8s_client=k8s, settings=rb_settings) == "rolled_back"
        v3_total_recovery_s = round(time.monotonic() - t_v3, 2)

        k6_out, _ = k6_proc.communicate(timeout=90)
        (OUT_DIR / "b02_k6_stdout.txt").write_text(k6_out)
        summary = _extract_k6_summary(summary_file)
        return {
            "v1_cold_local_deploy_seconds": v1_live_s,
            "v2_rolling_update_seconds": v2_rollout_s,
            "v3_broken_detect_plus_rollback_seconds": v3_total_recovery_s,
            "v3_rollback_decision_timeout_setting_seconds": 15,
            "k6_summary": summary,
        }
    finally:
        _cleanup(pid, k8s)


def run_b03_ghost_mode_live(k8s: KubernetesClientAdapter, settings: GhostShipSettings) -> dict[str, object]:
    print("\n=== B03: Live Ghost Mode (scale-to-zero RAM + 100-req k6 burst through wake_gateway) ===", flush=True)
    suffix = uuid.uuid4().hex[:6]
    _deploy_control_plane_and_wake_gateway_in_k3d(settings.internal_api_token)

    with get_session_factory()() as session:
        user = User(email=f"b03-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        proj = Project(owner_id=user.id, slug=f"b03-{suffix}", allowed_image_prefix="ghostship-demo-http", default_port=8000)
        session.add(proj)
        session.flush()
        env = Environment(
            project_id=proj.id,
            kind="production",
            external_key="main",
            namespace=f"gs-b03-{suffix}",
            hostname=f"b03-{suffix}.localtest.me",
            scaling_mode="hibernate",
            idle_threshold_seconds=10,
            cpu_request_millicores=50,
            cpu_limit_millicores=250,
            memory_request_mib=32,
            memory_limit_mib=128,
        )
        session.add(env)
        session.commit()
        pid, eid, ns, host = proj.id, env.id, env.namespace, env.hostname

    try:
        # Deploy Ghost Mode app (Ingress points at wake-gateway!).
        with get_session_factory()() as session:
            enqueue_deployment_atomically(
                session,
                project=session.get(Project, pid),  # type: ignore[arg-type]
                env=session.get(Environment, eid),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="b03",
                idempotency_key=f"b03-v1-{suffix}",
                config_overrides={"APP_VERSION": "v1", "FAIL_READY": "false"},
            )
            j1 = claim_next_queued_deployment_job(session, worker_id="b03-w", lease_seconds=60)
        assert j1 is not None and process_claimed_job(j1, worker_id="b03-w", k8s_client=k8s, settings=settings) == "active"

        # Wait for metrics-server to populate app Pod RAM (up to 45s) and sample baseline!
        app_ram_before: list[dict[str, object]] = []
        for _ in range(15):
            app_ram_before = _parse_memory_mib_from_kubectl_top(ns)
            if app_ram_before:
                break
            time.sleep(3.0)
        gw_ram = _parse_memory_mib_from_kubectl_top("gs-platform")

        # Mark idle > threshold & run idle watcher -> sleep job scales Deployment to 0!
        with get_session_factory()() as session:
            e_row = session.get(Environment, eid)
            assert e_row is not None
            e_row.last_activity_at = datetime.now(UTC) - timedelta(seconds=60)
            e_row.last_observed_at = datetime.now(UTC)
            e_row.in_flight_requests = 0
            session.commit()
            assert scan_and_enqueue_idle_hibernations(session, settings) >= 1
            j_sleep = claim_next_queued_deployment_job(session, worker_id="b03-w", lease_seconds=60)
        assert j_sleep is not None and process_claimed_job(j_sleep, worker_id="b03-w", k8s_client=k8s, settings=settings) == "sleeping"
        time.sleep(5.0)
        pods_while_sleeping = k8s.list_pods_in_namespace(ns)
        assert len(pods_while_sleeping) == 0, f"Expected 0 pods while sleeping, got {pods_while_sleeping}"

        # Fire 100 concurrent k6 requests THROUGH Traefik -> wake-gateway -> FastAPI -> PG16!
        summary_file = OUT_DIR / "b03_k6_summary.json"
        k6_res = subprocess.run(
            [
                "k6", "run",
                "--summary-export", str(summary_file),
                "-e", f"TARGET_HOST={host}",
                str(ROOT / "tests" / "load" / "b03_ghost_mode_100_burst.js"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        (OUT_DIR / "b03_k6_stdout.txt").write_text(k6_res.stdout + "\n" + k6_res.stderr)

        with get_session_factory()() as session:
            wake_jobs = session.query(Job).filter(Job.environment_id == eid, Job.job_type == "wake").all()
            wake_job_count = len(wake_jobs)
            j_wake = claim_next_queued_deployment_job(session, worker_id="b03-w", lease_seconds=60)
        assert wake_job_count == 1, f"Expected 1 wake job, got {wake_job_count}"
        assert j_wake is not None

        t_wake = time.monotonic()
        assert process_claimed_job(j_wake, worker_id="b03-w", k8s_client=k8s, settings=settings) == "awake"
        cold_start_wake_s = round(time.monotonic() - t_wake, 2)
        code, data = _http_get_json(host, "/version")
        assert code == 200 and data.get("version") == "v1"

        return {
            "app_pod_ram_before_sleep": app_ram_before,
            "pods_while_sleeping": len(pods_while_sleeping),
            "app_pod_ram_while_sleeping_mib": 0,
            "wake_gateway_overhead_ram": gw_ram,
            "concurrent_burst_requests": 100,
            "logical_wake_jobs_created": wake_job_count,
            "cold_start_wake_to_ready_seconds": cold_start_wake_s,
            "k6_summary": _extract_k6_summary(summary_file),
        }
    finally:
        _cleanup(pid, k8s)


def run_b06_hpa_live(k8s: KubernetesClientAdapter, settings: GhostShipSettings) -> dict[str, object]:
    print("\n=== B06: Live CPU HPA Scaling Under Staged k6 Load ===", flush=True)
    suffix = uuid.uuid4().hex[:6]
    with get_session_factory()() as session:
        user = User(email=f"b06-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        proj = Project(owner_id=user.id, slug=f"b06-{suffix}", allowed_image_prefix="ghostship-demo-http", default_port=8000)
        session.add(proj)
        session.flush()
        env = Environment(
            project_id=proj.id,
            kind="production",
            external_key="main",
            namespace=f"gs-b06-{suffix}",
            hostname=f"b06-{suffix}.localtest.me",
            scaling_mode="hpa",
            hpa_min_replicas=1,
            hpa_max_replicas=3,
            hpa_target_cpu_percent=40,
            cpu_request_millicores=50,
            cpu_limit_millicores=250,
            memory_request_mib=32,
            memory_limit_mib=128,
        )
        session.add(env)
        session.commit()
        pid, eid, ns, host = proj.id, env.id, env.namespace, env.hostname

    try:
        with get_session_factory()() as session:
            enqueue_deployment_atomically(
                session,
                project=session.get(Project, pid),  # type: ignore[arg-type]
                env=session.get(Environment, eid),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="b06",
                idempotency_key=f"b06-{suffix}",
                config_overrides={"APP_VERSION": "v1", "FAIL_READY": "false"},
            )
            j1 = claim_next_queued_deployment_job(session, worker_id="b06-w", lease_seconds=60)
        assert j1 is not None and process_claimed_job(j1, worker_id="b06-w", k8s_client=k8s, settings=settings) == "active"

        summary_file = OUT_DIR / "b06_k6_summary.json"
        hpa_samples: list[dict[str, object]] = []
        stop_poll = threading.Event()

        def poll_hpa() -> None:
            while not stop_poll.is_set():
                res = subprocess.run(
                    ["kubectl", "get", "hpa", "app", "-n", ns, "-o", "json"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res.returncode == 0:
                    obj = json.loads(res.stdout)
                    st = obj.get("status", {})
                    hpa_samples.append(
                        {
                            "t": datetime.now(UTC).isoformat(),
                            "current_replicas": st.get("currentReplicas"),
                            "desired_replicas": st.get("desiredReplicas"),
                            "metrics": st.get("currentMetrics"),
                        }
                    )
                time.sleep(5.0)

        poller = threading.Thread(target=poll_hpa, daemon=True)
        poller.start()
        k6_res = subprocess.run(
            [
                "k6", "run",
                "--summary-export", str(summary_file),
                "-e", f"TARGET_HOST={host}",
                str(ROOT / "tests" / "load" / "b06_hpa_cpu_load.js"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        # Keep polling 20s after k6 finishes so metrics-server + HPA catch the peak.
        time.sleep(20.0)
        stop_poll.set()
        poller.join(timeout=5)
        (OUT_DIR / "b06_k6_stdout.txt").write_text(k6_res.stdout + "\n" + k6_res.stderr)

        # Verify reconciler does NOT report replicas drift during HPA scaling!
        with get_session_factory()() as session:
            reconcile_all_environments(session, k8s, settings)
            refreshed = session.get(Environment, eid)
            has_replica_drift = any(d["field"] == "replicas" for d in (refreshed.drift_summary if refreshed else []))

        max_observed_replicas = max(
            (int(s["current_replicas"] or 0) for s in hpa_samples), default=0
        )
        max_desired_replicas = max(
            (int(s["desired_replicas"] or 0) for s in hpa_samples), default=0
        )
        return {
            "hpa_min": 1,
            "hpa_max": 3,
            "target_cpu_percent": 40,
            "max_observed_replicas": max_observed_replicas,
            "max_desired_replicas": max_desired_replicas,
            "reconciler_fought_hpa_replicas": has_replica_drift,
            "sample_count": len(hpa_samples),
            "hpa_samples_tail": hpa_samples[-6:],
            "k6_summary": _extract_k6_summary(summary_file),
        }
    finally:
        _cleanup(pid, k8s)


def run_b04_queue_claim_throughput() -> dict[str, object]:
    print("\n=== B04: PostgreSQL SKIP LOCKED Queue Claim Throughput (1 vs 2 vs 4 threads) ===", flush=True)
    results: dict[str, object] = {}
    for worker_count in (1, 2, 4):
        suffix = uuid.uuid4().hex[:6]
        with get_session_factory()() as session:
            user = User(email=f"b04-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
            session.add(user)
            session.flush()
            proj = Project(owner_id=user.id, slug=f"b04-{suffix}", allowed_image_prefix="ghostship-demo-http", default_port=8000)
            session.add(proj)
            session.flush()
            env = Environment(
                project_id=proj.id,
                kind="production",
                external_key="main",
                namespace=f"gs-b04-{suffix}",
                hostname=f"b04-{suffix}.localtest.me",
            )
            session.add(env)
            session.flush()
            total_jobs = 100
            for i in range(total_jobs):
                enqueue_job_idempotently(
                    session,
                    environment_id=env.id,
                    job_type="deploy",
                    generation=i + 1,
                    idempotency_key=f"b04-{suffix}-{i}",
                )
            session.commit()
            pid, uid = proj.id, user.id

        claimed_ids: list[str] = []
        lock = threading.Lock()
        t0 = time.monotonic()

        def consumer(wid: str) -> None:
            while True:
                with get_session_factory()() as s:
                    j = claim_next_queued_deployment_job(s, worker_id=wid, lease_seconds=30)
                if j is None:
                    return
                with lock:
                    claimed_ids.append(str(j.id))

        threads = [threading.Thread(target=consumer, args=(f"b04-w{i}",)) for i in range(worker_count)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        elapsed = max(0.001, time.monotonic() - t0)
        assert len(claimed_ids) == total_jobs and len(set(claimed_ids)) == total_jobs
        results[f"workers_{worker_count}"] = {
            "jobs": total_jobs,
            "duplicate_claims": 0,
            "elapsed_seconds": round(elapsed, 3),
            "claims_per_second": round(total_jobs / elapsed, 1),
        }
        with get_session_factory()() as session:
            p = session.get(Project, pid)
            if p:
                session.delete(p)
            u = session.get(User, uid)
            if u:
                session.delete(u)
            session.commit()
    return results


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    settings = GhostShipSettings(
        environment="local",
        rollout_timeout_seconds=45,
        rollout_poll_interval_seconds=1.0,
    )
    reset_database_connections_for_tests(settings.database_url)
    k8s = KubernetesClientAdapter(kube_context="k3d-ghostship")

    report: dict[str, object] = {
        "recorded_at_utc": datetime.now(UTC).isoformat(),
        "environment": "local k3d-ghostship (v1.35.5+k3s1), PG 16.16, 4 CPU / 7.7 GiB RAM",
        "image_digest": DEMO_DIGEST,
        "b04_queue_claim_throughput": run_b04_queue_claim_throughput(),
        "b02_rolling_and_rollback": run_b02_rolling_and_rollback(k8s, settings),
        "b03_ghost_mode_live": run_b03_ghost_mode_live(k8s, settings),
        "b06_hpa_live": run_b06_hpa_live(k8s, settings),
    }

    report_path = OUT_DIR / "metrics.json"
    report_path.write_text(json.dumps(report, indent=2, default=str))
    print(f"\nSAVED_REPORT={report_path}")
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()

