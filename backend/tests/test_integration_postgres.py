"""Real PostgreSQL integration tests for GhostShip concurrency, locking, fencing, and invariants.

Runs against ghostship-postgres (127.0.0.1:5433) with a real migrated schema.
External GitHub API calls use an explicit FakeGitHubClient (labeled).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth.auth_service import seed_default_operator_user
from app.config import GhostShipSettings
from app.db.database import get_session_factory, reset_database_connections_for_tests
from app.db.models import Build, Environment, Job, Project, User, WebhookEvent
from app.deployments.deployment_service import enqueue_deployment_atomically, validate_scaling_policy
from app.errors import PermanentDeploymentError
from app.hibernation.wake_coordinator import request_single_flight_environment_wake
from app.integrations.github.build_callback_handler import process_verified_build_callback
from app.integrations.github.github_api_client import VerifiedPullRequest, VerifiedWorkflowRun
from app.integrations.github.webhook_handler import process_github_webhook_event
from app.jobs.environment_lock import (
    release_environment_lock,
    renew_environment_lock,
    try_acquire_environment_lock,
)
from app.jobs.job_queue import (
    claim_next_queued_deployment_job,
    complete_job_with_fence,
    enqueue_job_idempotently,
    extend_job_lease_heartbeat,
    sweep_expired_job_leases,
)
from app.main import app

DEMO_DIGEST = (
    "ghostship-demo-http@sha256:"
    "7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6"
)


class FakeGitHubClient:
    """Explicit fake adapter for GitHub REST verification in DB integration tests."""

    def __init__(
        self,
        runs: dict[int, VerifiedWorkflowRun] | None = None,
        prs: dict[int, VerifiedPullRequest] | None = None,
    ) -> None:
        self.runs = runs or {}
        self.prs = prs or {}

    def fetch_workflow_run(self, _repo_full_name: str, workflow_run_id: int) -> VerifiedWorkflowRun:
        return self.runs[workflow_run_id]

    def fetch_pull_request(self, _repo_full_name: str, pr_number: int) -> VerifiedPullRequest:
        return self.prs[pr_number]


def _make_settings() -> GhostShipSettings:
    return GhostShipSettings(
        environment="local",
        github_webhook_secret="test-webhook-secret",
        github_callback_secret="test-callback-secret",
        ghostship_cluster_cpu_millicores=4000,
        ghostship_cluster_memory_mib=4096,
        ghostship_platform_reserve_cpu_millicores=500,
        ghostship_platform_reserve_memory_mib=512,
        preview_max_per_project=2,
    )


def _create_user_project_env(
    settings: GhostShipSettings,
    *,
    repo_id: int | None = None,
    pr_previews_enabled: bool = False,
    scaling_mode: str = "fixed",
) -> tuple[User, Project, Environment]:
    suffix = uuid.uuid4().hex[:8]
    with get_session_factory()() as session:
        user = User(email=f"u-{suffix}@local.test", password_hash="scrypt$AA==$AA==", role="operator")
        session.add(user)
        session.flush()
        project = Project(
            owner_id=user.id,
            slug=f"proj-{suffix}",
            repo_id=repo_id,
            repo_full_name=f"owner/repo-{suffix}" if repo_id else None,
            allowed_image_prefix="ghostship-demo-http",
            default_port=8000,
            ready_path="/readyz",
            health_path="/healthz",
            pr_previews_enabled=pr_previews_enabled,
        )
        session.add(project)
        session.flush()
        env = Environment(
            project_id=project.id,
            kind="production",
            external_key="main",
            namespace=f"gs-test-{suffix}",
            hostname=f"test-{suffix}.localtest.me",
            desired_state="running",
            observed_status="pending",
            scaling_mode=scaling_mode,
            cpu_request_millicores=100,
            cpu_limit_millicores=500,
            memory_request_mib=64,
            memory_limit_mib=256,
        )
        session.add(env)
        session.commit()
        session.refresh(user)
        session.refresh(project)
        session.refresh(env)
        return user, project, env


@pytest.fixture(autouse=True)
def _bind_real_pg() -> None:
    reset_database_connections_for_tests(GhostShipSettings().database_url)


@pytest.mark.integration_db
def test_concurrent_workers_never_claim_same_job_lease() -> None:
    settings = _make_settings()
    _, project, env = _create_user_project_env(settings)
    with get_session_factory()() as session:
        # Enqueue 1 unique job (idempotency check) + duplicate key returns existing.
        j1, c1 = enqueue_job_idempotently(
            session,
            environment_id=env.id,
            job_type="deploy",
            generation=1,
            idempotency_key=f"dup-{uuid.uuid4()}",
            commit=True,
        )
        j2, c2 = enqueue_job_idempotently(
            session,
            environment_id=env.id,
            job_type="deploy",
            generation=1,
            idempotency_key=j1.idempotency_key,
            commit=True,
        )
        assert c1 is True and c2 is False and j1.id == j2.id

    def worker_claim(idx: int) -> str | None:
        with get_session_factory()() as session:
            claimed = claim_next_queued_deployment_job(
                session, worker_id=f"w-{idx}", lease_seconds=30
            )
            return str(claimed.id) if claimed and claimed.id == j1.id else None

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = [r for r in pool.map(worker_claim, range(6)) if r is not None]
    assert results == [str(j1.id)]

    # Cleanup
    with get_session_factory()() as session:
        session.delete(session.get(Project, project.id))
        session.commit()


@pytest.mark.integration_db
def test_env_lock_fencing_stale_worker_and_lease_sweeper() -> None:
    settings = _make_settings()
    _, project, env = _create_user_project_env(settings)
    with get_session_factory()() as session:
        job, _ = enqueue_job_idempotently(
            session,
            environment_id=env.id,
            job_type="deploy",
            generation=1,
            idempotency_key=f"fence-{uuid.uuid4()}",
            max_attempts=2,
            commit=True,
        )
        lock1 = try_acquire_environment_lock(
            session, environment_id=env.id, job_id=job.id, worker_id="w1", lease_seconds=30
        )
        assert lock1 is not None and lock1.fence_epoch == 1

        # Second worker cannot acquire while lock1 is active.
        lock_busy = try_acquire_environment_lock(
            session, environment_id=env.id, job_id=uuid.uuid4(), worker_id="w2", lease_seconds=30
        )
        assert lock_busy is None
        assert release_environment_lock(session, lock1) is True

        # Simulate stale worker trying to complete a job whose lease_epoch advanced.
        claimed = claim_next_queued_deployment_job(session, worker_id="w1", lease_seconds=1)
        assert claimed is not None
        old_epoch = claimed.lease_epoch

        # Expire lease manually and sweep -> requeued (attempt 1 < 2).
        expired_now = datetime.now(UTC) + timedelta(seconds=10)
        requeued, dead = sweep_expired_job_leases(session, now=expired_now)
        assert requeued >= 1 and dead == 0

        # Stale worker w1 MUST fail to finalize with old_epoch.
        assert (
            complete_job_with_fence(
                session,
                job_id=claimed.id,
                worker_id="w1",
                lease_epoch=old_epoch,
                final_state="succeeded",
            )
            is False
        )

        # Worker w2 claims attempt 2 (available_at <= future) and exhausts -> dead_letter.
        claimed2 = claim_next_queued_deployment_job(
            session, worker_id="w2", lease_seconds=1, now=expired_now + timedelta(seconds=60)
        )
        assert claimed2 is not None and claimed2.id == claimed.id and claimed2.attempt == 2
        requeued2, dead2 = sweep_expired_job_leases(
            session, now=expired_now + timedelta(seconds=120)
        )
        assert dead2 >= 1
        refreshed = session.get(Job, claimed.id)
        assert refreshed is not None and refreshed.state == "dead_letter"

        session.delete(session.get(Project, project.id))
        session.commit()


@pytest.mark.integration_db
def test_expired_lease_cannot_heartbeat_or_complete_before_sweeper() -> None:
    settings = _make_settings()
    _, project, env = _create_user_project_env(settings)
    with get_session_factory()() as session:
        job, _ = enqueue_job_idempotently(
            session,
            environment_id=env.id,
            job_type="deploy",
            generation=1,
            idempotency_key=f"expired-{uuid.uuid4()}",
            commit=True,
        )
        start = datetime.now(UTC)
        claimed = claim_next_queued_deployment_job(
            session, worker_id="crashed-worker", lease_seconds=1, now=start
        )
        assert claimed is not None and claimed.id == job.id
        expired_epoch = claimed.lease_epoch
        lock = try_acquire_environment_lock(
            session,
            environment_id=env.id,
            job_id=job.id,
            worker_id="crashed-worker",
            lease_seconds=1,
            now=start,
        )
        assert lock is not None

        # The worker resumes after losing its lease, before a sweeper can run.
        expired_at = start + timedelta(seconds=2)
        assert not extend_job_lease_heartbeat(
            session,
            job_id=job.id,
            worker_id="crashed-worker",
            lease_epoch=claimed.lease_epoch,
            lease_seconds=30,
            now=expired_at,
        )
        assert not complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id="crashed-worker",
            lease_epoch=claimed.lease_epoch,
            now=expired_at,
        )
        assert not renew_environment_lock(session, lock, lease_seconds=30, now=expired_at)
        assert session.get(Job, job.id).state == "running"

        requeued, dead = sweep_expired_job_leases(session, now=expired_at)
        assert (requeued, dead) == (1, 0)
        recovered = claim_next_queued_deployment_job(
            session,
            worker_id="replacement-worker",
            lease_seconds=30,
            now=expired_at + timedelta(seconds=60),
        )
        assert recovered is not None and recovered.id == job.id
        assert recovered.lease_epoch > expired_epoch
        assert complete_job_with_fence(
            session,
            job_id=job.id,
            worker_id="replacement-worker",
            lease_epoch=recovered.lease_epoch,
            now=expired_at + timedelta(seconds=61),
        )
        session.delete(session.get(Project, project.id))
        session.commit()


@pytest.mark.integration_db
def test_duplicate_webhook_stale_build_and_closed_pr_tombstone() -> None:
    settings = _make_settings()
    repo_id = int(uuid.uuid4().int % 1_000_000_000)
    _, project, env = _create_user_project_env(
        settings, repo_id=repo_id, pr_previews_enabled=True
    )

    def sign(body: bytes) -> str:
        return "sha256=" + hmac.new(
            settings.github_webhook_secret.encode(), body, hashlib.sha256
        ).hexdigest()

    with get_session_factory()() as session:
        push_payload = {
            "ref": "refs/heads/main",
            "after": "newsha2222222222222222222222222222222222",
            "repository": {"id": repo_id},
        }
        raw_push = json.dumps(push_payload).encode()
        delivery = f"del-{uuid.uuid4()}"
        res1 = process_github_webhook_event(
            session,
            raw_body=raw_push,
            payload=push_payload,
            event_type="push",
            delivery_id=delivery,
            signature_header=sign(raw_push),
            settings=settings,
        )
        res2 = process_github_webhook_event(
            session,
            raw_body=raw_push,
            payload=push_payload,
            event_type="push",
            delivery_id=delivery,
            signature_header=sign(raw_push),
            settings=settings,
        )
        assert res1["status"] == "processed"
        assert res2["status"] == "duplicate"

        # Slow OLD build finishing late must be marked superseded!
        old_run_id = int(uuid.uuid4().int % 1_000_000_000)
        fake_gh = FakeGitHubClient(
            runs={
                old_run_id: VerifiedWorkflowRun(
                    run_id=old_run_id,
                    run_attempt=1,
                    repository_id=repo_id,
                    path=project.allowed_workflow_path,
                    head_sha="oldsha1111111111111111111111111111111111",
                    head_branch="main",
                    status="completed",
                    conclusion="success",
                    html_url="https://github.com/example/run/1",
                )
            }
        )
        stale_res = process_verified_build_callback(
            session,
            payload={
                "repository_id": repo_id,
                "workflow_run_id": old_run_id,
                "run_attempt": 1,
                "workflow_path": project.allowed_workflow_path,
                "ref": "refs/heads/main",
                "commit_sha": "oldsha1111111111111111111111111111111111",
                "image_ref": DEMO_DIGEST,
                "status": "success",
            },
            callback_token=settings.github_callback_secret,
            github_client=fake_gh,
            settings=settings,
        )
        assert stale_res["status"] == "superseded"

        # PR previews: open PR 1 & PR 2 OK; PR 3 hits cap=2; close PR 1 tombstones; late build rejected.
        for pr_num in (1, 2):
            pr_body = {
                "action": "opened",
                "pull_request": {
                    "number": pr_num,
                    "head": {"sha": f"pr{pr_num}sha", "repo": {"id": repo_id}},
                    "base": {"repo": {"id": repo_id}},
                },
                "repository": {"id": repo_id},
            }
            raw = json.dumps(pr_body).encode()
            process_github_webhook_event(
                session,
                raw_body=raw,
                payload=pr_body,
                event_type="pull_request",
                delivery_id=f"del-{uuid.uuid4()}",
                signature_header=sign(raw),
                settings=settings,
            )

        pr3_body = {
            "action": "opened",
            "pull_request": {
                "number": 3,
                "head": {"sha": "pr3sha", "repo": {"id": repo_id}},
                "base": {"repo": {"id": repo_id}},
            },
            "repository": {"id": repo_id},
        }
        raw3 = json.dumps(pr3_body).encode()
        with pytest.raises(PermanentDeploymentError, match="cap"):
            process_github_webhook_event(
                session,
                raw_body=raw3,
                payload=pr3_body,
                event_type="pull_request",
                delivery_id=f"del-{uuid.uuid4()}",
                signature_header=sign(raw3),
                settings=settings,
            )

        close_body = {
            "action": "closed",
            "pull_request": {
                "number": 1,
                "head": {"sha": "pr1sha", "repo": {"id": repo_id}},
                "base": {"repo": {"id": repo_id}},
            },
            "repository": {"id": repo_id},
        }
        raw_close = json.dumps(close_body).encode()
        process_github_webhook_event(
            session,
            raw_body=raw_close,
            payload=close_body,
            event_type="pull_request",
            delivery_id=f"del-{uuid.uuid4()}",
            signature_header=sign(raw_close),
            settings=settings,
        )

        # Late build for closed PR #1 must NOT resurrect it!
        pr1_run_id = int(uuid.uuid4().int % 1_000_000_000)
        fake_gh.runs[pr1_run_id] = VerifiedWorkflowRun(
            run_id=pr1_run_id,
            run_attempt=1,
            repository_id=repo_id,
            path=project.allowed_workflow_path,
            head_sha="pr1sha",
            head_branch="pr-1",
            status="completed",
            conclusion="success",
            html_url="https://github.com/example/run/pr1",
        )
        fake_gh.prs[1] = VerifiedPullRequest(
            number=1, state="closed", head_sha="pr1sha", head_repo_id=repo_id, base_repo_id=repo_id
        )
        late_pr_res = process_verified_build_callback(
            session,
            payload={
                "repository_id": repo_id,
                "workflow_run_id": pr1_run_id,
                "run_attempt": 1,
                "workflow_path": project.allowed_workflow_path,
                "ref": "refs/pull/1/head",
                "commit_sha": "pr1sha",
                "pr_number": 1,
                "image_ref": DEMO_DIGEST,
                "status": "success",
            },
            callback_token=settings.github_callback_secret,
            github_client=fake_gh,
            settings=settings,
        )
        assert late_pr_res["status"] == "superseded"

        # Cleanup
        session.query(WebhookEvent).filter(WebhookEvent.repo_id == repo_id).delete()
        session.query(Build).filter(Build.repo_id == repo_id).delete()
        session.delete(session.get(Project, project.id))
        session.commit()


@pytest.mark.integration_db
def test_ghost_mode_100_concurrent_requests_create_single_wake_job() -> None:
    settings = _make_settings()
    _, project, env = _create_user_project_env(settings, scaling_mode="hibernate")
    with get_session_factory()() as session:
        row = session.get(Environment, env.id)
        assert row is not None
        row.desired_state = "sleeping"
        row.observed_status = "sleeping"
        session.commit()

    def hit_wake(_i: int) -> tuple[str, str | None, int]:
        with get_session_factory()() as session:
            result = request_single_flight_environment_wake(session, environment_id=env.id)
            return result.outcome, result.job_id, result.wake_epoch

    with ThreadPoolExecutor(max_workers=20) as pool:
        outcomes = list(pool.map(hit_wake, range(100)))

    initiated = [o for o in outcomes if o[0] == "wake_initiated"]
    assert len(initiated) == 1
    unique_job_ids = {o[1] for o in outcomes if o[1] is not None}
    assert len(unique_job_ids) == 1

    with get_session_factory()() as session:
        wake_jobs = session.query(Job).filter(Job.environment_id == env.id, Job.job_type == "wake").all()
        assert len(wake_jobs) == 1

        # Explicitly stopped env must NOT auto-wake.
        row = session.get(Environment, env.id)
        assert row is not None
        row.desired_state = "stopped"
        row.observed_status = "stopped"
        session.commit()
        stopped_res = request_single_flight_environment_wake(session, environment_id=env.id)
        assert stopped_res.outcome == "not_wakeable"

        session.delete(session.get(Project, project.id))
        session.commit()


@pytest.mark.integration_db
def test_api_auth_secret_redaction_and_owner_isolation() -> None:
    settings = GhostShipSettings()
    with get_session_factory()() as session:
        seed_default_operator_user(session, settings)

    client = TestClient(app)
    assert client.get("/api/v1/projects").status_code == 401
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": settings.operator_email, "password": settings.operator_password},
    )
    assert login_resp.status_code == 200

    slug = f"api-test-{uuid.uuid4().hex[:6]}"
    create_resp = client.post(
        "/api/v1/projects",
        json={"slug": slug, "allowed_image_prefix": "ghostship-demo-http", "default_port": 8000},
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["id"]
    env_id = create_resp.json()["production_environment"]["id"]

    # Secret stored encrypted in DB, masked on read!
    secret_resp = client.post(
        f"/api/v1/environments/{env_id}/variables",
        json={"key": "API_SECRET_TOKEN", "value": "top-secret-xyz", "kind": "secret"},
    )
    assert secret_resp.status_code == 201
    assert secret_resp.json()["value"] == "••••"
    vars_resp = client.get(f"/api/v1/environments/{env_id}/variables")
    assert vars_resp.status_code == 200
    assert "top-secret-xyz" not in vars_resp.text

    # Enqueue validation rejects mutually exclusive invalid scaling mode!
    with pytest.raises(PermanentDeploymentError):
        validate_scaling_policy(
            scaling_mode="both",
            cpu_request_millicores=100,
            hpa_min_replicas=1,
            hpa_max_replicas=2,
            max_replicas_cap=10,
        )

    # Cleanup
    with get_session_factory()() as session:
        p = session.get(Project, uuid.UUID(project_id))
        if p is not None:
            session.delete(p)
            session.commit()


@pytest.mark.integration_db
def test_atomic_deploy_enqueue_is_idempotent() -> None:
    settings = _make_settings()
    _, project, env = _create_user_project_env(settings)
    idem = f"atomic-{uuid.uuid4()}"
    with get_session_factory()() as session:
        d1, j1, c1 = enqueue_deployment_atomically(
            session,
            project=project,
            env=env,
            image_ref=DEMO_DIGEST,
            settings=settings,
            cause="manual_deploy",
            actor="tester",
            idempotency_key=idem,
        )
        d2, j2, c2 = enqueue_deployment_atomically(
            session,
            project=project,
            env=env,
            image_ref=DEMO_DIGEST,
            settings=settings,
            cause="manual_deploy",
            actor="tester",
            idempotency_key=idem,
        )
        assert c1 is True and c2 is False
        assert d1.id == d2.id and j1.id == j2.id

        session.delete(session.get(Project, project.id))
        session.commit()

