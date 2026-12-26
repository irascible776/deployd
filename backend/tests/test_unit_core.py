"""Fast unit tests for pure GhostShip domain logic (zero DB/K8s required)."""

from __future__ import annotations

import hashlib
import hmac
import random
import uuid

import pytest
from fastapi.testclient import TestClient

from app.auth.auth_service import (
    create_signed_session_token,
    hash_password,
    verify_password,
    verify_signed_session_token,
)
from app.auth.secrets_cipher import decrypt_secret_value, encrypt_secret_value
from app.config import GhostShipSettings
from app.deployments.state_machine import (
    can_start_automatic_rollback,
    validate_deployment_transition,
)
from app.errors import InvalidStateTransitionError, PermanentDeploymentError
from app.integrations.github.webhook_handler import verify_github_hmac_signature
from app.jobs.retry_policy import calculate_retry_backoff_seconds, should_retry_error
from app.logging_config import redact_sensitive_mapping
from app.orchestrator.kubernetes_client import ObservedDeploymentState
from app.orchestrator.manifest_builder import (
    DesiredWorkloadSpec,
    build_deployment_manifest,
    build_deterministic_hostname,
    build_deterministic_namespace_name,
    build_hpa_manifest,
    build_wake_gateway_ingress_manifest,
    has_ghostship_ownership_labels,
    validate_container_port,
    validate_http_path,
    validate_image_digest_reference,
    validate_project_slug,
)
from app.reconciliation.drift_detector import detect_deployment_drift
from app.resources.capacity_admission import (
    ClusterCapacityBudget,
    EnvironmentResourceRequest,
    check_capacity_admission,
)
from app.resources.placement_strategy import ClusterNodeCandidate, select_target_cluster

DEMO_DIGEST = (
    "ghostship-demo-http@sha256:"
    "7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6"
)


def _sample_spec(**overrides: object) -> DesiredWorkloadSpec:
    defaults: dict[str, object] = {
        "project_id": "proj-1",
        "environment_id": "env-1",
        "environment_kind": "production",
        "namespace": "gs-demo-11111111-prod",
        "hostname": "demo.localtest.me",
        "revision_id": "rev-1",
        "generation": 2,
        "image_ref": DEMO_DIGEST,
        "container_port": 8000,
        "ready_path": "/readyz",
        "health_path": "/healthz",
        "cpu_request_millicores": 100,
        "cpu_limit_millicores": 500,
        "memory_request_mib": 64,
        "memory_limit_mib": 256,
        "replicas": 1,
    }
    defaults.update(overrides)
    return DesiredWorkloadSpec(**defaults)  # type: ignore[arg-type]


def test_manifest_builder_enforces_digest_and_security_defaults() -> None:
    with pytest.raises(PermanentDeploymentError):
        validate_image_digest_reference("ghcr.io/org/app:latest", ("ghcr.io/",))
    with pytest.raises(PermanentDeploymentError):
        validate_image_digest_reference(
            "docker.io/evil/app@sha256:" + "a" * 64, ("ghcr.io/",)
        )
    assert validate_image_digest_reference(DEMO_DIGEST, ("ghostship-demo-http",)) == DEMO_DIGEST

    with pytest.raises(PermanentDeploymentError):
        validate_container_port(0)
    with pytest.raises(PermanentDeploymentError):
        validate_http_path("../etc/passwd", "ready_path")
    assert validate_project_slug("Demo-App") == "demo-app"

    dep = build_deployment_manifest(_sample_spec())
    pod_spec = dep["spec"]["template"]["spec"]
    container = pod_spec["containers"][0]
    assert pod_spec["automountServiceAccountToken"] is False
    assert pod_spec["securityContext"]["runAsNonRoot"] is True
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert "ALL" in container["securityContext"]["capabilities"]["drop"]
    assert dep["spec"]["replicas"] == 1
    assert has_ghostship_ownership_labels(dep["metadata"]["labels"], "env-1") is True
    assert has_ghostship_ownership_labels({"app": "foreign"}, "env-1") is False


def test_manifest_builder_hpa_omits_replicas_and_hibernate_routes_to_gateway() -> None:
    hpa_spec = _sample_spec(scaling_mode="hpa", hpa_min_replicas=1, hpa_max_replicas=4)
    dep = build_deployment_manifest(hpa_spec)
    assert "replicas" not in dep["spec"]
    hpa = build_hpa_manifest(hpa_spec)
    assert hpa["spec"]["minReplicas"] == 1
    assert hpa["spec"]["maxReplicas"] == 4

    with pytest.raises(PermanentDeploymentError):
        build_hpa_manifest(_sample_spec(scaling_mode="hibernate"))

    sleep_spec = _sample_spec(
        scaling_mode="hibernate",
        wake_gateway_service_name="wake-gateway",
        wake_gateway_port=8090,
    )
    ingress = build_wake_gateway_ingress_manifest(sleep_spec)
    assert ingress["metadata"]["namespace"] == "gs-platform"
    backend = ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]
    assert backend["name"] == "wake-gateway"
    assert backend["port"]["number"] == 8090


def test_deterministic_names_for_prod_and_preview() -> None:
    assert build_deterministic_namespace_name("demo", "abcdef123456", "production") == (
        "gs-demo-abcdef12-prod"
    )
    assert build_deterministic_namespace_name("demo", "abcdef123456", "preview", pr_number=42) == (
        "gs-demo-abcdef12-pr-42"
    )
    assert build_deterministic_hostname("demo", "localtest.me", "preview", pr_number=42) == (
        "demo-pr42.localtest.me"
    )


def test_state_machine_enforces_allowed_transitions() -> None:
    validate_deployment_transition("queued", "validating")
    validate_deployment_transition("failed", "rolling_back")
    validate_deployment_transition("rolling_back", "rollback_failed")
    with pytest.raises(InvalidStateTransitionError):
        validate_deployment_transition("failed", "active")
    assert can_start_automatic_rollback("failed", "rev-0") is True
    assert can_start_automatic_rollback("failed", None) is False


def test_capacity_admission_and_placement_strategies() -> None:
    budget = ClusterCapacityBudget(
        total_cpu_millicores=1000,
        total_memory_mib=1024,
        platform_reserve_cpu_millicores=500,
        platform_reserve_memory_mib=512,
    )
    ok = check_capacity_admission(
        budget,
        other_reserved_cpu_millicores=100,
        other_reserved_memory_mib=128,
        request=EnvironmentResourceRequest(100, 300, 128, 256, replicas=1, include_rolling_surge=True),
    )
    assert ok.admitted is True

    denied = check_capacity_admission(
        budget,
        other_reserved_cpu_millicores=100,
        other_reserved_memory_mib=300,
        request=EnvironmentResourceRequest(100, 300, 128, 256, replicas=1, include_rolling_surge=True),
    )
    assert denied.admitted is False
    assert "memory" in denied.reason.lower()

    # Classic 3-server example from handoff docs: 2 / 5 / 1 GiB free, need 4 GiB.
    nodes = [
        ClusterNodeCandidate("server-1", 4000, 2048),
        ClusterNodeCandidate("server-2", 4000, 5120),
        ClusterNodeCandidate("server-3", 4000, 1024),
    ]
    picked = select_target_cluster(nodes, required_cpu_millicores=500, required_memory_mib=4096)
    assert picked is not None and picked.name == "server-2"

    more_nodes = [
        ClusterNodeCandidate("a", 4000, 3000),
        ClusterNodeCandidate("b", 4000, 6000),
    ]
    assert select_target_cluster(
        more_nodes, required_cpu_millicores=100, required_memory_mib=1000, strategy="best_fit"
    ).name == "a"  # type: ignore[union-attr]
    assert select_target_cluster(
        more_nodes, required_cpu_millicores=100, required_memory_mib=1000, strategy="least_allocated"
    ).name == "b"  # type: ignore[union-attr]


def test_drift_detector_ignores_hpa_replicas_and_flags_foreign_resource() -> None:
    owned_labels = {
        "app.kubernetes.io/managed-by": "ghostship",
        "ghostship.io/environment-id": "env-1",
    }
    observed_hpa = ObservedDeploymentState(
        exists=True,
        namespace="gs-demo",
        labels=owned_labels,
        spec_replicas=5,
        image_ref=DEMO_DIGEST,
        container_port=8000,
        ready_path="/readyz",
        cpu_request_millicores=100,
        cpu_limit_millicores=500,
        memory_request_mib=64,
        memory_limit_mib=256,
    )
    assert (
        detect_deployment_drift(
            environment_id="env-1",
            desired_state="running",
            desired_image_ref=DEMO_DIGEST,
            desired_replicas=1,
            desired_container_port=8000,
            desired_ready_path="/readyz",
            desired_cpu_request_millicores=100,
            desired_cpu_limit_millicores=500,
            desired_memory_request_mib=64,
            desired_memory_limit_mib=256,
            scaling_mode="hpa",
            observed=observed_hpa,
        )
        == []
    )

    drifts_fixed = detect_deployment_drift(
        environment_id="env-1",
        desired_state="running",
        desired_image_ref=DEMO_DIGEST,
        desired_replicas=1,
        desired_container_port=8000,
        desired_ready_path="/readyz",
        desired_cpu_request_millicores=100,
        desired_cpu_limit_millicores=500,
        desired_memory_request_mib=64,
        desired_memory_limit_mib=1024,
        scaling_mode="fixed",
        observed=observed_hpa,
    )
    assert {item.field for item in drifts_fixed} == {"replicas", "memory_limit_mib"}

    foreign = ObservedDeploymentState(exists=True, namespace="gs-demo", labels={"app": "manual"})
    foreign_drift = detect_deployment_drift(
        environment_id="env-1",
        desired_state="running",
        desired_image_ref=DEMO_DIGEST,
        desired_replicas=1,
        desired_container_port=8000,
        desired_ready_path="/readyz",
        desired_cpu_request_millicores=100,
        desired_cpu_limit_millicores=500,
        desired_memory_request_mib=64,
        desired_memory_limit_mib=256,
        scaling_mode="fixed",
        observed=foreign,
    )
    assert [d.field for d in foreign_drift] == ["ownership_labels"]


def test_retry_policy_auth_secrets_hmac_and_redaction() -> None:
    from app.errors import TransientInfrastructureError

    assert should_retry_error(TransientInfrastructureError("TIMEOUT", "blip"), 1, 3) is True
    assert should_retry_error(TransientInfrastructureError("TIMEOUT", "blip"), 3, 3) is False
    assert should_retry_error(PermanentDeploymentError("BAD_IMAGE", "bad"), 1, 3) is False
    delay = calculate_retry_backoff_seconds(
        2, base_seconds=2.0, max_seconds=30.0, rng=random.Random(42)
    )
    assert 2.0 <= delay <= 4.0

    hashed = hash_password("super-secret-pw")
    assert verify_password("super-secret-pw", hashed) is True
    assert verify_password("wrong", hashed) is False

    settings = GhostShipSettings(environment="local", session_signing_key="test-key-123")
    uid = uuid.uuid4()
    token = create_signed_session_token(uid, "op@localhost", settings, now_timestamp=1000)
    assert verify_signed_session_token(token, settings, now_timestamp=1005)["uid"] == str(uid)  # type: ignore[index]
    assert verify_signed_session_token(token + "x", settings, now_timestamp=1005) is None
    assert verify_signed_session_token(token, settings, now_timestamp=100000) is None

    encrypted = encrypt_secret_value("my-db-password", settings)
    assert encrypted != "my-db-password"
    assert decrypt_secret_value(encrypted, settings) == "my-db-password"

    body = b'{"ref":"refs/heads/main"}'
    sig = "sha256=" + hmac.new(b"wh-sec", body, hashlib.sha256).hexdigest()
    assert verify_github_hmac_signature(body, sig, "wh-sec") is True
    assert verify_github_hmac_signature(body + b" ", sig, "wh-sec") is False

    redacted = redact_sensitive_mapping(
        {"api_key": "123", "safe": "ok", "nested": {"auth_token": "xyz"}}
    )
    assert redacted == {"api_key": "[REDACTED]", "safe": "ok", "nested": {"auth_token": "[REDACTED]"}}


def test_wake_gateway_response_semantics() -> None:
    import importlib.util
    from pathlib import Path
    from unittest.mock import AsyncMock, MagicMock, patch

    gw_path = Path(__file__).resolve().parents[2] / "wake_gateway" / "main.py"
    spec = importlib.util.spec_from_file_location("wake_gateway_main", gw_path)
    assert spec and spec.loader
    gw_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw_module)

    fake_resolve = MagicMock(status_code=200)
    fake_resolve.json.return_value = {
        "environment_id": "env-1",
        "desired_state": "sleeping",
        "observed_status": "sleeping",
        "service_url": "http://app.gs-demo.svc.cluster.local.:80",
        "tombstone": False,
        "wake": {
            "outcome": "wake_initiated",
            "environment_status": "waking",
            "wake_epoch": 1,
            "job_id": "job-1",
            "retry_after_seconds": 3,
        },
    }

    fake_client = AsyncMock()
    fake_client.post.return_value = fake_resolve
    fake_client.__aenter__.return_value = fake_client

    with patch.object(gw_module.httpx, "AsyncClient", return_value=fake_client):
        client = TestClient(gw_module.app)
        html_resp = client.get("/", headers={"host": "demo.localtest.me", "accept": "text/html"})
        assert html_resp.status_code == 503
        assert html_resp.headers["retry-after"] == "3"
        assert "Waking" in html_resp.text

        post_resp = client.post("/submit", headers={"host": "demo.localtest.me"})
        assert post_resp.status_code == 503
        assert post_resp.json()["safe_to_retry"] is False
        assert "NOT replayed" in post_resp.json()["message"]


def test_prometheus_memory_history_parser_and_unavailable_fallback() -> None:
    from unittest.mock import MagicMock, patch

    import httpx

    from app.monitoring.prometheus_client import fetch_environment_memory_history

    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "status": "success",
        "data": {
            "result": [
                {
                    "metric": {},
                    "values": [
                        [1000, "15.4609375"],
                        [1120, "16.2890625"],
                        ["bad", "not-a-number"],
                    ],
                }
            ]
        },
    }
    with patch("app.monitoring.prometheus_client.httpx.get", return_value=fake_resp):
        history = fetch_environment_memory_history(
            "http://prometheus:9090", "gs-live-demo", now_timestamp=2000
        )
    assert history["status"] == "ok"
    assert history["points"] == [
        {"timestamp": 1000, "memory_mib": 15.46},
        {"timestamp": 1120, "memory_mib": 16.29},
    ]

    with patch(
        "app.monitoring.prometheus_client.httpx.get",
        side_effect=httpx.ConnectError("unreachable"),
    ):
        empty = fetch_environment_memory_history(
            "http://prometheus:9090", "gs-live-demo", now_timestamp=2000
        )
    assert empty["status"] == "unavailable"
    assert empty["points"] == []



def test_private_callers_are_limited_to_production_http() -> None:
    from app.orchestrator.manifest_builder import build_network_policy_manifest

    caller = "gs-frontend-abcd-prod"
    default = build_network_policy_manifest(_sample_spec())["spec"]
    assert "Ingress" in default["policyTypes"]
    assert caller not in str(default)
    for rule in default["ingress"]:
        assert rule["from"]
        for peer in rule["from"]:
            assert peer == {"podSelector": {}} or peer["namespaceSelector"]["matchLabels"][
                "kubernetes.io/metadata.name"
            ] in {"gs-platform", "kube-system"}
    linked = _sample_spec(allowed_source_namespaces=(caller,))
    rules = build_network_policy_manifest(linked)["spec"]["ingress"]
    grants = [rule for rule in rules if caller in str(rule)]
    assert len(grants) == 1
    assert grants[0]["ports"] == [{"port": "http", "protocol": "TCP"}]
    preview = _sample_spec(environment_kind="preview", allowed_source_namespaces=(caller,))
    assert build_network_policy_manifest(preview)["spec"] == default


def test_release_probe_budgets_and_hpa_reservation() -> None:
    from app.config import ProbeTimings
    from app.db.models import Environment
    from app.deployments.deployment_service import reserved_replicas

    settings = GhostShipSettings(startup_period_seconds=7, readiness_timeout_seconds=4)
    snapshot = settings.model_dump(include=set(ProbeTimings.model_fields))
    spec = _sample_spec(probe_timings=ProbeTimings.model_validate(snapshot))
    container = build_deployment_manifest(spec)["spec"]["template"]["spec"]["containers"][0]
    assert container["startupProbe"]["periodSeconds"] == 7
    assert container["readinessProbe"]["timeoutSeconds"] == 4
    assert "secrets_master_key" not in snapshot
    env = Environment(scaling_mode="hpa", desired_replicas=1, hpa_max_replicas=5)
    assert reserved_replicas(env) == 5
    env.scaling_mode = "fixed"
    assert reserved_replicas(env) == 1


def test_revision_changes_do_not_disclose_values() -> None:
    from app.db.models import Revision
    from app.main import changed_revision_fields

    before = Revision(config_snapshot={"secret_versions": {"TOKEN": 1}})
    after = Revision(config_snapshot={"secret_versions": {"TOKEN": 2}, "config_env": {"MODE": "private"}})
    assert changed_revision_fields(after, before) == ["config_env.MODE", "secret_versions.TOKEN"]


def test_quota_reserves_cpu_and_memory_for_draining_pod_during_rollback() -> None:
    from app.orchestrator.manifest_builder import build_resource_quota_manifest

    spec = _sample_spec(replicas=1, memory_limit_mib=96)
    quota = build_resource_quota_manifest(spec)["spec"]["hard"]
    assert quota["pods"] == "3"
    assert quota["requests.cpu"] == "300m"
    assert quota["limits.memory"] == "288Mi"
