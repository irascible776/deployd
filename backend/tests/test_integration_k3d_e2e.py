"""Real end-to-end integration tests against ghostship-postgres + live k3d-ghostship + Traefik."""

from __future__ import annotations

import json
import time
import uuid
from urllib.request import Request, urlopen

import pytest

from app.config import GhostShipSettings
from app.db.database import get_session_factory, reset_database_connections_for_tests
from app.db.models import Deployment, Environment, Project, User
from app.deployments.deployment_service import enqueue_deployment_atomically
from app.jobs.job_queue import claim_next_queued_deployment_job, enqueue_job_idempotently
from app.orchestrator.deployment_worker import process_claimed_job
from app.orchestrator.kubernetes_client import KubernetesClientAdapter
from app.reconciliation.state_reconciler import reconcile_all_environments

DEMO_DIGEST = (
    "ghostship-demo-http@sha256:"
    "7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6"
)


def _http_get_with_host(hostname: str, path: str, port: int = 8080) -> tuple[int, dict[str, object]]:
    last_error: Exception | None = None
    for _ in range(10):
        try:
            req = Request(f"http://127.0.0.1:{port}{path}", headers={"Host": hostname})
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except Exception as error:
            last_error = error
            time.sleep(1.0)
    raise AssertionError(f"Failed GET http://{hostname}:{port}{path}: {last_error}")


@pytest.mark.integration_k8s
def test_full_k3d_deploy_rollback_reconcile_drift_hpa_and_cleanup() -> None:
    settings = GhostShipSettings(
        environment="local",
        rollout_timeout_seconds=35,
        rollout_poll_interval_seconds=1.0,
        ghostship_cluster_cpu_millicores=3000,
        ghostship_cluster_memory_mib=3584,
        ghostship_platform_reserve_cpu_millicores=500,
        ghostship_platform_reserve_memory_mib=1024,
    )
    reset_database_connections_for_tests(settings.database_url)
    k8s = KubernetesClientAdapter(kube_context="k3d-ghostship")
    suffix = uuid.uuid4().hex[:6]

    with get_session_factory()() as session:
        user = User(email=f"e2e-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        project = Project(
            owner_id=user.id,
            slug=f"e2e-{suffix}",
            allowed_image_prefix="ghostship-demo-http",
            default_port=8000,
            ready_path="/readyz",
            health_path="/healthz",
        )
        session.add(project)
        session.flush()
        env = Environment(
            project_id=project.id,
            kind="production",
            external_key="main",
            namespace=f"gs-e2e-{suffix}",
            hostname=f"e2e-{suffix}.localtest.me",
            desired_state="running",
            observed_status="pending",
            cpu_request_millicores=50,
            cpu_limit_millicores=250,
            memory_request_mib=32,
            memory_limit_mib=128,
            desired_replicas=1,
        )
        session.add(env)
        session.commit()
        project_id, env_id, namespace, hostname = project.id, env.id, env.namespace, env.hostname

    try:
        # 1. Deploy v1 via real Postgres queue -> real worker -> real k3d + Traefik!
        with get_session_factory()() as session:
            d1, j1, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, project_id),  # type: ignore[arg-type]
                env=session.get(Environment, env_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="e2e-test",
                idempotency_key=f"e2e-v1-{suffix}",
                config_overrides={"APP_VERSION": "v1", "FAIL_READY": "false"},
            )
            claimed1 = claim_next_queued_deployment_job(session, worker_id="e2e-w1", lease_seconds=60)
        assert claimed1 is not None and claimed1.id == j1.id
        outcome1 = process_claimed_job(
            claimed1, worker_id="e2e-w1", k8s_client=k8s, settings=settings
        )
        if outcome1 != "active":
            with get_session_factory()() as session:
                dep_diag = session.get(Deployment, d1.id)
                obs_diag = k8s.observe_deployment_state(namespace)
                print("DEPLOY_ERR:", dep_diag.error_reason if dep_diag else None)
                print("OBS_STATE:", obs_diag)
        assert outcome1 == "active"

        status_code, payload_v1 = _http_get_with_host(hostname, "/version")
        assert status_code == 200 and payload_v1["version"] == "v1"

        # 2. Roll out healthy v2 -> live URL serves v2!
        with get_session_factory()() as session:
            _, j2, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, project_id),  # type: ignore[arg-type]
                env=session.get(Environment, env_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="e2e-test",
                idempotency_key=f"e2e-v2-{suffix}",
                config_overrides={"APP_VERSION": "v2", "FAIL_READY": "false"},
            )
            claimed2 = claim_next_queued_deployment_job(session, worker_id="e2e-w1", lease_seconds=60)
        assert claimed2 is not None and claimed2.id == j2.id
        assert process_claimed_job(claimed2, worker_id="e2e-w1", k8s_client=k8s, settings=settings) == "active"

        # Wait briefly for Traefik endpoint update if rolling pod was still terminating.
        for _ in range(10):
            _, payload_v2 = _http_get_with_host(hostname, "/version")
            if payload_v2["version"] == "v2":
                break
            time.sleep(1.0)
        assert payload_v2["version"] == "v2"

        # 3. Roll out BROKEN v3 (FAIL_READY=true) -> auto-rollback restores v2!
        rollback_settings = settings.model_copy(update={"rollout_timeout_seconds": 15})
        with get_session_factory()() as session:
            d3, j3, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, project_id),  # type: ignore[arg-type]
                env=session.get(Environment, env_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=rollback_settings,
                cause="manual_deploy",
                actor="e2e-test",
                idempotency_key=f"e2e-v3-broken-{suffix}",
                config_overrides={"APP_VERSION": "v3", "FAIL_READY": "true"},
            )
            claimed3 = claim_next_queued_deployment_job(session, worker_id="e2e-w1", lease_seconds=60)
        assert claimed3 is not None and claimed3.id == j3.id
        t_start = time.monotonic()
        outcome3 = process_claimed_job(
            claimed3, worker_id="e2e-w1", k8s_client=k8s, settings=rollback_settings
        )
        rollback_total_s = round(time.monotonic() - t_start, 2)
        assert outcome3 == "rolled_back"
        print(f"MEASURED_BROKEN_V3_DETECT_PLUS_ROLLBACK_SECONDS={rollback_total_s}")
        _, payload_after = _http_get_with_host(hostname, "/version")
        assert payload_after["version"] == "v2"

        # 4. Simulate drift (manual kubectl scale to 2) -> reconciler detects replicas drift!
        k8s.scale_deployment_replicas(namespace, str(env_id), 2)
        with get_session_factory()() as session:
            rec_summary = reconcile_all_environments(session, k8s, settings)
            refreshed = session.get(Environment, env_id)
            assert refreshed is not None
            assert any(item["field"] == "replicas" for item in refreshed.drift_summary)
        assert rec_summary["drifted"] >= 1

        # 5. Switch to HPA mode -> real K8s HPA created, drift detector ignores replicas!
        with get_session_factory()() as session:
            env_row = session.get(Environment, env_id)
            assert env_row is not None
            env_row.scaling_mode = "hpa"
            env_row.hpa_min_replicas = 1
            env_row.hpa_max_replicas = 3
            session.commit()
            _, j_hpa, _ = enqueue_deployment_atomically(
                session,
                project=session.get(Project, project_id),  # type: ignore[arg-type]
                env=session.get(Environment, env_id),  # type: ignore[arg-type]
                image_ref=DEMO_DIGEST,
                settings=settings,
                cause="manual_deploy",
                actor="e2e-test",
                idempotency_key=f"e2e-hpa-{suffix}",
                config_overrides={"APP_VERSION": "v2", "FAIL_READY": "false"},
            )
            claimed_hpa = claim_next_queued_deployment_job(
                session, worker_id="e2e-w1", lease_seconds=60
            )
        assert claimed_hpa is not None and claimed_hpa.id == j_hpa.id
        assert process_claimed_job(claimed_hpa, worker_id="e2e-w1", k8s_client=k8s, settings=settings) == "active"
        assert k8s.check_hpa_exists(namespace) is True

        # Reconcile should ignore replicas drift while scaling_mode == 'hpa'.
        with get_session_factory()() as session:
            reconcile_all_environments(session, k8s, settings)
            env_after_hpa = session.get(Environment, env_id)
            assert env_after_hpa is not None
            assert all(item["field"] != "replicas" for item in env_after_hpa.drift_summary)

        # 6. Simulate crash after K8s apply (DB stuck at deploying) -> reconciler recovers active!
        with get_session_factory()() as session:
            env_row = session.get(Environment, env_id)
            dep_row = session.query(Deployment).filter(
                Deployment.environment_id == env_id,
                Deployment.generation == env_row.desired_generation,  # type: ignore[union-attr]
            ).first()
            assert env_row is not None and dep_row is not None
            env_row.observed_status = "updating"
            dep_row.status = "deploying"
            session.commit()
            rec_crash = reconcile_all_environments(session, k8s, settings)
            assert rec_crash["resumed_verifications"] >= 1
            session.refresh(env_row)
            session.refresh(dep_row)
            assert env_row.observed_status == "running"
            assert dep_row.status == "active"

        # 7. Stop removes HPA cleanly before scaling to 0!
        with get_session_factory()() as session:
            env_row = session.get(Environment, env_id)
            assert env_row is not None
            env_row.desired_state = "stopped"
            env_row.desired_generation += 1
            enqueue_job_idempotently(
                session,
                environment_id=env_id,
                job_type="stop",
                generation=env_row.desired_generation,
                idempotency_key=f"e2e-stop-{suffix}",
                commit=True,
            )
            claimed_stop = claim_next_queued_deployment_job(
                session, worker_id="e2e-w1", lease_seconds=60
            )
        assert claimed_stop is not None
        assert process_claimed_job(claimed_stop, worker_id="e2e-w1", k8s_client=k8s, settings=settings) == "stopped"
        assert k8s.check_hpa_exists(namespace) is False

    finally:
        # 8. Always clean up owned namespace + DB rows!
        with get_session_factory()() as session:
            env_row = session.get(Environment, env_id)
            if env_row is not None:
                env_row.tombstone = True
                env_row.desired_state = "deleted"
                env_row.desired_generation += 1
                enqueue_job_idempotently(
                    session,
                    environment_id=env_id,
                    job_type="delete",
                    generation=env_row.desired_generation,
                    idempotency_key=f"e2e-del-{suffix}",
                    commit=True,
                )
                claimed_del = claim_next_queued_deployment_job(
                    session, worker_id="e2e-w1", lease_seconds=60
                )
                if claimed_del is not None:
                    process_claimed_job(
                        claimed_del, worker_id="e2e-w1", k8s_client=k8s, settings=settings
                    )
            proj = session.get(Project, project_id)
            if proj is not None:
                owner_id = proj.owner_id
                session.delete(proj)
                owner = session.get(User, owner_id)
                if owner is not None:
                    session.delete(owner)
                session.commit()

