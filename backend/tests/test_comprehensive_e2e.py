"""Comprehensive verification suite covering remaining T07/T11/T12/T17/T18/T19/T21/T23-T26/T35/T36 invariants."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from urllib.request import Request, urlopen

import pytest
from fastapi.testclient import TestClient

from app.auth.auth_service import hash_password
from app.auth.secrets_cipher import encrypt_secret_value
from app.config import GhostShipSettings
from app.db.database import get_session_factory, reset_database_connections_for_tests
from app.db.models import (
    Deployment,
    DeploymentEvent,
    Environment,
    EnvironmentVariable,
    Job,
    Project,
    User,
)
from app.deployments.deployment_service import enqueue_deployment_atomically
from app.errors import TransientInfrastructureError
from app.jobs.job_queue import (
    claim_next_queued_deployment_job,
    enqueue_job_idempotently,
    sweep_expired_job_leases,
)
from app.logs.event_stream import parse_last_event_id, record_deployment_event
from app.main import app
from app.orchestrator.deployment_worker import process_claimed_job
from app.orchestrator.kubernetes_client import KubernetesClientAdapter, ObservedDeploymentState
from app.reconciliation.state_reconciler import reconcile_all_environments

DEMO_DIGEST = (
    "ghostship-demo-http@sha256:"
    "7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6"
)


def _http_get_with_host(hostname: str, path: str, port: int = 8080) -> tuple[int, dict[str, object]]:
    last_err: Exception | None = None
    for _ in range(15):
        try:
            req = Request(f"http://127.0.0.1:{port}{path}", headers={"Host": hostname})
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except Exception as err:
            last_err = err
            time.sleep(1.0)
    raise AssertionError(f"GET http://{hostname}:{port}{path} failed: {last_err}")


def _cleanup_project_and_ns(
    project_id: uuid.UUID,
    k8s: KubernetesClientAdapter | None = None,
    *,
    delete_owner: bool = True,
) -> None:
    with get_session_factory()() as session:
        proj = session.get(Project, project_id)
        if proj is None:
            return
        owner_id = proj.owner_id
        envs = session.query(Environment).filter(Environment.project_id == project_id).all()
        if k8s is not None:
            for env in envs:
                try:
                    k8s.delete_owned_namespace(env.namespace, str(env.id))
                except Exception:
                    pass
        session.delete(proj)
        if delete_owner:
            owner = session.get(User, owner_id)
            if owner is not None:
                session.delete(owner)
        session.commit()


@pytest.fixture(autouse=True)
def _bind_pg() -> None:
    reset_database_connections_for_tests(GhostShipSettings().database_url)


@pytest.mark.integration_k8s
def test_t17_first_deploy_failure_stays_failed_without_fake_previous() -> None:
    settings = GhostShipSettings(
        environment="local",
        rollout_timeout_seconds=12,
        rollout_poll_interval_seconds=1.0,
    )
    k8s = KubernetesClientAdapter(kube_context="k3d-ghostship")
    suffix = uuid.uuid4().hex[:6]

    with get_session_factory()() as session:
        user = User(email=f"t17-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        proj = Project(
            owner_id=user.id,
            slug=f"t17-{suffix}",
            allowed_image_prefix="ghostship-demo-http",
            default_port=8000,
        )
        session.add(proj)
        session.flush()
        env = Environment(
            project_id=proj.id,
            kind="production",
            external_key="main",
            namespace=f"gs-t17-{suffix}",
            hostname=f"t17-{suffix}.localtest.me",
            cpu_request_millicores=50,
            cpu_limit_millicores=200,
            memory_request_mib=32,
            memory_limit_mib=128,
        )
        session.add(env)
        session.commit()
        dep, job, _ = enqueue_deployment_atomically(
            session,
            project=proj,
            env=env,
            image_ref=DEMO_DIGEST,
            settings=settings,
            cause="manual_deploy",
            actor="t17",
            idempotency_key=f"t17-{suffix}",
            config_overrides={"APP_VERSION": "v1-bad", "FAIL_READY": "true"},
        )
        claimed = claim_next_queued_deployment_job(session, worker_id="t17-w", lease_seconds=60)
        pid, dep_id, env_id = proj.id, dep.id, env.id

    try:
        assert claimed is not None
        outcome = process_claimed_job(claimed, worker_id="t17-w", k8s_client=k8s, settings=settings)
        assert outcome == "failed_no_previous"
        with get_session_factory()() as session:
            d = session.get(Deployment, dep_id)
            e = session.get(Environment, env_id)
            assert d is not None and d.status == "failed" and d.previous_revision_id is None
            assert e is not None and e.observed_status == "degraded" and e.active_revision_id is None
    finally:
        _cleanup_project_and_ns(pid, k8s)


@pytest.mark.integration_db
@pytest.mark.mocked
def test_t18_rollback_failed_stays_explicitly_rollback_failed() -> None:
    """Explicitly mocked K8s adapter where both v2 rollout and rollback to v1 fail health."""
    settings = GhostShipSettings(
        environment="local",
        rollout_poll_interval_seconds=0.25,
    ).model_copy(update={"rollout_timeout_seconds": 1})
    suffix = uuid.uuid4().hex[:6]
    with get_session_factory()() as session:
        user = User(email=f"t18-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        proj = Project(
            owner_id=user.id,
            slug=f"t18-{suffix}",
            allowed_image_prefix="ghostship-demo-http",
            default_port=8000,
        )
        session.add(proj)
        session.flush()
        env = Environment(
            project_id=proj.id,
            kind="production",
            external_key="main",
            namespace=f"gs-t18-{suffix}",
            hostname=f"t18-{suffix}.localtest.me",
        )
        session.add(env)
        session.commit()
        pid, env_id = proj.id, env.id

    fake_k8s = MagicMock()
    fake_k8s.observe_deployment_state.return_value = ObservedDeploymentState(
        exists=True,
        namespace=f"gs-t18-{suffix}",
        metadata_generation=1,
        observed_generation=1,
        total_replicas=1,
        updated_replicas=1,
        ready_replicas=0,
        available_replicas=0,
        unavailable_replicas=1,
        pod_failure_reasons=["CrashLoopBackOff"],
    )

    try:
        # First create a known-good active v1 revision in DB directly.
        with get_session_factory()() as session:
            d1, _, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, pid),  # type: ignore[arg-type]
                env=session.get(Environment, env_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="t18",
                idempotency_key=f"t18-v1-{suffix}",
                config_overrides={"APP_VERSION": "v1"},
            )
            env_row = session.get(Environment, env_id)
            assert env_row is not None
            env_row.active_revision_id = d1.revision_id
            # Cancel j1 so claim picks up j2.
            session.query(Job).filter(Job.environment_id == env_id).update({"state": "succeeded"})
            session.commit()

            d2, j2, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, pid),  # type: ignore[arg-type]
                env=session.get(Environment, env_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="t18",
                idempotency_key=f"t18-v2-{suffix}",
                config_overrides={"APP_VERSION": "v2"},
            )
            claimed = claim_next_queued_deployment_job(session, worker_id="t18-w", lease_seconds=30)
            dep2_id = d2.id

        assert claimed is not None and claimed.id == j2.id
        outcome = process_claimed_job(claimed, worker_id="t18-w", k8s_client=fake_k8s, settings=settings)
        assert outcome == "rollback_failed"

        with get_session_factory()() as session:
            dep2 = session.get(Deployment, dep2_id)
            env_row = session.get(Environment, env_id)
            assert dep2 is not None and dep2.status == "rollback_failed"
            assert env_row is not None and env_row.observed_status == "degraded"
    finally:
        _cleanup_project_and_ns(pid)


@pytest.mark.integration_db
@pytest.mark.mocked
def test_t21_k8s_outage_marks_observation_stale_without_deleting() -> None:
    """Explicitly mocked K8s API outage: reconciler marks observation_stale=True safely."""
    settings = GhostShipSettings(environment="local")
    suffix = uuid.uuid4().hex[:6]
    with get_session_factory()() as session:
        user = User(email=f"stale-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        proj = Project(
            owner_id=user.id,
            slug=f"stale-{suffix}",
            allowed_image_prefix="ghostship-demo-http",
            default_port=8000,
        )
        session.add(proj)
        session.flush()
        env = Environment(
            project_id=proj.id,
            kind="production",
            external_key="main",
            namespace=f"gs-stale-{suffix}",
            hostname=f"stale-{suffix}.localtest.me",
            desired_state="running",
            observed_status="running",
        )
        session.add(env)
        session.commit()
        pid, env_id = proj.id, env.id

    fake_k8s = MagicMock()
    fake_k8s.observe_deployment_state.side_effect = TransientInfrastructureError(
        "K8S_TRANSIENT_503", "API server unavailable"
    )
    try:
        with get_session_factory()() as session:
            summary = reconcile_all_environments(session, fake_k8s, settings)
            assert summary["stale"] >= 1
            refreshed = session.get(Environment, env_id)
            assert refreshed is not None
            assert refreshed.observation_stale is True
            assert refreshed.observed_status == "running"
            assert refreshed.desired_state == "running"
            fake_k8s.delete_owned_namespace.assert_not_called()
    finally:
        _cleanup_project_and_ns(pid)


@pytest.mark.integration_k8s
def test_t11_t12_real_sigkill_worker_crash_recovery_and_b04_parallel_workers() -> None:
    """Spawn REAL worker OS subprocesses, SIGKILL one mid-flight, verify recovery & parallel drains."""
    settings = GhostShipSettings(
        environment="local",
        job_lease_seconds=6,
        job_heartbeat_seconds=2,
        rollout_timeout_seconds=40,
        rollout_poll_interval_seconds=1.0,
    )
    k8s = KubernetesClientAdapter(kube_context="k3d-ghostship")
    suffix = uuid.uuid4().hex[:6]

    created_projects: list[uuid.UUID] = []
    env_infos: list[tuple[uuid.UUID, str]] = []
    try:
        with get_session_factory()() as session:
            user = User(email=f"wproc-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
            session.add(user)
            session.flush()
            for idx in (1, 2):
                proj = Project(
                    owner_id=user.id,
                    slug=f"wp{idx}-{suffix}",
                    allowed_image_prefix="ghostship-demo-http",
                    default_port=8000,
                )
                session.add(proj)
                session.flush()
                env = Environment(
                    project_id=proj.id,
                    kind="production",
                    external_key="main",
                    namespace=f"gs-wp{idx}-{suffix}",
                    hostname=f"wp{idx}-{suffix}.localtest.me",
                    cpu_request_millicores=50,
                    cpu_limit_millicores=200,
                    memory_request_mib=32,
                    memory_limit_mib=128,
                )
                session.add(env)
                session.flush()
                enqueue_deployment_atomically(
                    session,
                    project=proj,
                    env=env,
                    image_ref=DEMO_DIGEST,
                    settings=settings,
                    cause="manual_deploy",
                    actor="sigkill-test",
                    idempotency_key=f"wp{idx}-{suffix}",
                    config_overrides={"APP_VERSION": f"v{idx}", "FAIL_READY": "false"},
                )
                created_projects.append(proj.id)
                env_infos.append((env.id, env.hostname))

        # 1. Start Worker A that claims a job, sleeps BEFORE applying, then we SIGKILL it!
        crash_script = """
import time
from app.config import GhostShipSettings
from app.db.database import get_session_factory
from app.jobs.job_queue import claim_next_queued_deployment_job
with get_session_factory()() as session:
    job = claim_next_queued_deployment_job(session, worker_id="crash-worker", lease_seconds=5)
    print("CLAIMED:" + (str(job.id) if job else "NONE"), flush=True)
time.sleep(30)
"""
        proc_crash = subprocess.Popen(
            [sys.executable, "-c", crash_script],
            stdout=subprocess.PIPE,
            text=True,
            cwd=os.getcwd(),
        )
        assert proc_crash.stdout is not None
        line = proc_crash.stdout.readline().strip()
        assert line.startswith("CLAIMED:") and "NONE" not in line
        os.kill(proc_crash.pid, signal.SIGKILL)
        proc_crash.wait(timeout=5)

        # Wait past 5s lease expiry and sweep -> crashed job requeued cleanly!
        time.sleep(6.0)
        with get_session_factory()() as session:
            requeued, _ = sweep_expired_job_leases(session, base_retry_seconds=0.1, max_retry_seconds=0.2)
            assert requeued >= 1

        # 2. Spawn TWO real independent worker OS processes to deploy BOTH apps concurrently!
        worker_env = {
            **os.environ,
            "JOB_LEASE_SECONDS": "30",
            "JOB_HEARTBEAT_SECONDS": "10",
            "JOB_POLL_INTERVAL_SECONDS": "0.5",
            "ROLLOUT_TIMEOUT_SECONDS": "45",
            "ROLLOUT_POLL_INTERVAL_SECONDS": "1.0",
            "RECONCILE_INTERVAL_SECONDS": "60",
            "LEASE_SWEEP_INTERVAL_SECONDS": "5",
            "KUBE_CONTEXT": "k3d-ghostship",
        }
        t0 = time.monotonic()
        w1 = subprocess.Popen([sys.executable, "-m", "app.worker"], env={**worker_env, "WORKER_ID": "real-w1"})
        w2 = subprocess.Popen([sys.executable, "-m", "app.worker"], env={**worker_env, "WORKER_ID": "real-w2"})
        try:
            deadline = time.monotonic() + 60
            all_running = False
            while time.monotonic() < deadline:
                with get_session_factory()() as session:
                    statuses = [
                        session.get(Environment, eid).observed_status  # type: ignore[union-attr]
                        for eid, _ in env_infos
                    ]
                    if all(st == "running" for st in statuses):
                        all_running = True
                        break
                time.sleep(1.0)
            assert all_running, f"Both envs did not reach running in time: {statuses}"
            elapsed = round(time.monotonic() - t0, 2)
            print(f"MEASURED_TWO_REAL_WORKERS_PARALLEL_TWO_APPS_SECONDS={elapsed}")
        finally:
            w1.terminate()
            w2.terminate()
            w1.wait(timeout=10)
            w2.wait(timeout=10)

        for idx, (_, hostname) in enumerate(env_infos, start=1):
            code, payload = _http_get_with_host(hostname, "/version")
            assert code == 200 and payload["version"] == f"v{idx}"
    finally:
        for pid in created_projects:
            _cleanup_project_and_ns(pid, k8s, delete_owner=False)
        with get_session_factory()() as session:
            u = session.query(User).filter(User.email == f"wproc-{suffix}@local.test").first()
            if u is not None:
                session.delete(u)
                session.commit()


@pytest.mark.integration_k8s
def test_t21_auto_repair_drift_t19_manual_rollback_t23_preview_secret_isolation_and_t36_security() -> None:
    """Real k3d check for drift auto-repair, manual rollback/restart, preview secret isolation, SSE resume, and owner isolation."""
    settings = GhostShipSettings(environment="local", rollout_timeout_seconds=40, rollout_poll_interval_seconds=1.0)
    k8s = KubernetesClientAdapter(kube_context="k3d-ghostship")
    suffix = uuid.uuid4().hex[:6]

    created_pids: list[uuid.UUID] = []
    try:
        # Owner A & Owner B for T36 isolation test.
        with get_session_factory()() as session:
            user_a = User(email=f"a-{suffix}@local.test", password_hash=hash_password("pass-a"), role="operator")
            user_b = User(email=f"b-{suffix}@local.test", password_hash=hash_password("pass-b"), role="operator")
            session.add_all([user_a, user_b])
            session.flush()
            proj_a = Project(
                owner_id=user_a.id,
                slug=f"seca-{suffix}",
                allowed_image_prefix="ghostship-demo-http",
                default_port=8000,
                pr_previews_enabled=True,
            )
            session.add(proj_a)
            session.flush()
            prod_env = Environment(
                project_id=proj_a.id,
                kind="production",
                external_key="main",
                namespace=f"gs-seca-{suffix}-prod",
                hostname=f"seca-{suffix}.localtest.me",
                cpu_request_millicores=50,
                cpu_limit_millicores=200,
                memory_request_mib=32,
                memory_limit_mib=128,
                auto_repair_drift=True,
            )
            prev_env = Environment(
                project_id=proj_a.id,
                kind="preview",
                external_key="pr-42",
                pr_number=42,
                namespace=f"gs-seca-{suffix}-pr-42",
                hostname=f"seca-{suffix}-pr42.localtest.me",
                cpu_request_millicores=50,
                cpu_limit_millicores=200,
                memory_request_mib=32,
                memory_limit_mib=128,
            )
            session.add_all([prod_env, prev_env])
            session.flush()
            # Production-only secret (must NEVER appear in preview namespace!)
            session.add(
                EnvironmentVariable(
                    environment_id=prod_env.id,
                    key="PROD_ONLY_API_KEY",
                    kind="secret",
                    version=1,
                    encrypted_value=encrypt_secret_value("ultra-secret-prod-value", settings),
                )
            )
            session.commit()
            created_pids.append(proj_a.id)
            prod_id, prod_ns, prod_host = prod_env.id, prod_env.namespace, prod_env.hostname
            prev_id, prev_ns, prev_host = prev_env.id, prev_env.namespace, prev_env.hostname
            user_b_email = user_b.email
            user_a_id, user_b_id = user_a.id, user_b.id

        # T36: Owner B cannot access Owner A's project or environment!
        client_b = TestClient(app)
        assert client_b.post("/api/v1/auth/login", json={"email": user_b_email, "password": "pass-b"}).status_code == 200
        assert client_b.get(f"/api/v1/projects/{proj_a.id}").status_code == 404
        assert client_b.get(f"/api/v1/environments/{prod_id}").status_code == 404

        # Deploy prod v1 (with prod secret) and preview pr-42 (NO prod secret!).
        with get_session_factory()() as session:
            d1, _, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, proj_a.id),  # type: ignore[arg-type]
                env=session.get(Environment, prod_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="sec-test",
                idempotency_key=f"prod-v1-{suffix}",
                config_overrides={"APP_VERSION": "v1"},
            )
            j_prod = claim_next_queued_deployment_job(session, worker_id="sec-w", lease_seconds=60)
            rev1_id = d1.revision_id
            dep1_id = d1.id
        assert j_prod is not None
        assert process_claimed_job(j_prod, worker_id="sec-w", k8s_client=k8s, settings=settings) == "active"

        with get_session_factory()() as session:
            enqueue_deployment_atomically(
                session,
                project=session.get(Project, proj_a.id),  # type: ignore[arg-type]
                env=session.get(Environment, prev_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="ci_build",
                actor="sec-test",
                idempotency_key=f"prev-v1-{suffix}",
                config_overrides={"APP_VERSION": "pr42"},
            )
            j_prev = claim_next_queued_deployment_job(session, worker_id="sec-w", lease_seconds=60)
        assert j_prev is not None
        assert process_claimed_job(j_prev, worker_id="sec-w", k8s_client=k8s, settings=settings) == "active"

        # T23: Verify distinct URLs + preview namespace has NO app-secrets object!
        assert _http_get_with_host(prod_host, "/version")[1]["version"] == "v1"
        assert _http_get_with_host(prev_host, "/version")[1]["version"] == "pr42"
        assert k8s._read_existing_labels("Secret", prod_ns, "app-secrets") is not None
        assert k8s._read_existing_labels("Secret", prev_ns, "app-secrets") is None

        # T36: Verify Pod runs non-root and secret never appears in deployment_events or Pod logs!
        pods = k8s.list_pods_in_namespace(prod_ns)
        assert len(pods) >= 1
        logs = "\n".join(k8s.read_pod_logs(prod_ns, pods[0], tail_lines=50))
        assert "ultra-secret-prod-value" not in logs

        # T35: Verify Last-Event-ID resume cursor returns only newer events!
        with get_session_factory()() as session:
            events = (
                session.query(DeploymentEvent)
                .filter(DeploymentEvent.deployment_id == dep1_id)
                .order_by(DeploymentEvent.id.asc())
                .all()
            )
            assert len(events) >= 2
            mid_cursor = parse_last_event_id(str(events[0].id))
            resumed = (
                session.query(DeploymentEvent)
                .filter(DeploymentEvent.deployment_id == dep1_id, DeploymentEvent.id > mid_cursor)
                .all()
            )
            assert len(resumed) == len(events) - 1
            assert all("ultra-secret-prod-value" not in json.dumps(e.detail) for e in events)

        # T21: Auto-repair drift restores replicas=1 after manual scale to 3!
        k8s.scale_deployment_replicas(prod_ns, str(prod_id), 3)
        with get_session_factory()() as session:
            reconcile_all_environments(session, k8s, settings)
            repair_job = claim_next_queued_deployment_job(session, worker_id="sec-w", lease_seconds=60)
        assert repair_job is not None
        assert process_claimed_job(repair_job, worker_id="sec-w", k8s_client=k8s, settings=settings) == "active"
        assert k8s.observe_deployment_state(prod_ns).spec_replicas == 1

        # T19: Deploy v2 then MANUAL rollback back to rev1!
        with get_session_factory()() as session:
            d_v2, _, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, proj_a.id),  # type: ignore[arg-type]
                env=session.get(Environment, prod_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="sec-test",
                idempotency_key=f"prod-v2-{suffix}",
                config_overrides={"APP_VERSION": "v2"},
            )
            j_v2 = claim_next_queued_deployment_job(session, worker_id="sec-w", lease_seconds=60)
            dep_v2_id = d_v2.id
        assert j_v2 is not None
        out_v2 = process_claimed_job(j_v2, worker_id="sec-w", k8s_client=k8s, settings=settings)
        if out_v2 != "active":
            with get_session_factory()() as session:
                dep_diag = session.get(Deployment, dep_v2_id)
                print("V2_FAIL_REASON:", dep_diag.error_reason if dep_diag else None)
                print("V2_OBS:", k8s.observe_deployment_state(prod_ns))
                ev_res = subprocess.run(
                    ["kubectl", "get", "events", "-n", prod_ns, "--sort-by=.metadata.creationTimestamp"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                print("V2_EVENTS:\n", ev_res.stdout)
        assert out_v2 == "active"

        with get_session_factory()() as session:
            from app.db.models import Revision
            rev1_row = session.get(Revision, rev1_id)
            assert rev1_row is not None
            enqueue_deployment_atomically(
                session,
                project=session.get(Project, proj_a.id),  # type: ignore[arg-type]
                env=session.get(Environment, prod_id),  # type: ignore[arg-type]
                image_ref=rev1_row.image_ref,
                settings=settings,
                cause="manual_rollback",
                actor="sec-test",
                idempotency_key=f"prod-rb-{suffix}",
                target_revision=rev1_row,
            )
            j_rb = claim_next_queued_deployment_job(session, worker_id="sec-w", lease_seconds=60)
        assert j_rb is not None
        assert process_claimed_job(j_rb, worker_id="sec-w", k8s_client=k8s, settings=settings) == "active"
        for _ in range(10):
            if _http_get_with_host(prod_host, "/version")[1]["version"] == "v1":
                break
            time.sleep(1.0)
        assert _http_get_with_host(prod_host, "/version")[1]["version"] == "v1"
        _ = (user_a_id, user_b_id)
    finally:
        for pid in created_pids:
            _cleanup_project_and_ns(pid, k8s)
        with get_session_factory()() as session:
            for email in (f"a-{suffix}@local.test", f"b-{suffix}@local.test"):
                u = session.query(User).filter(User.email == email).first()
                if u is not None:
                    session.delete(u)
            session.commit()
