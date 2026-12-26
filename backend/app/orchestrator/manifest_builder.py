"""Pure functions that validate inputs and build deterministic GhostShip Kubernetes manifests.

Zero Kubernetes SDK or database imports so every rule is fast and trivial to unit test.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.config import ProbeTimings
from app.errors import PermanentDeploymentError
from app.resources.capacity_admission import ROLLOUT_HEADROOM_PODS

MANAGED_BY_LABEL = "app.kubernetes.io/managed-by"
MANAGED_BY_VALUE = "ghostship"
PROJECT_ID_LABEL = "ghostship.io/project-id"
ENVIRONMENT_ID_LABEL = "ghostship.io/environment-id"
ENVIRONMENT_KIND_LABEL = "ghostship.io/environment-kind"
GENERATION_ANNOTATION = "ghostship.io/generation"
REVISION_ID_ANNOTATION = "ghostship.io/revision-id"

APP_RESOURCE_NAME = "app"
CONFIGMAP_NAME = "app-config"
SECRET_NAME = "app-secrets"

SLUG_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$")
DIGEST_PATTERN = re.compile(r"^.+@sha256:[a-f0-9]{64}$")
ENV_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


@dataclass(frozen=True)
class DesiredWorkloadSpec:
    project_id: str
    environment_id: str
    environment_kind: str
    namespace: str
    hostname: str
    revision_id: str
    generation: int
    image_ref: str
    container_port: int
    ready_path: str
    health_path: str
    cpu_request_millicores: int
    cpu_limit_millicores: int
    memory_request_mib: int
    memory_limit_mib: int
    replicas: int
    rollout_timeout_seconds: int = 90
    scaling_mode: str = "fixed"
    hpa_min_replicas: int = 1
    hpa_max_replicas: int = 4
    hpa_target_cpu_percent: int = 60
    ingress_class_name: str = "traefik"
    wake_gateway_service_name: str | None = None
    wake_gateway_port: int | None = None
    config_env: dict[str, str] = field(default_factory=dict)
    secret_env: dict[str, str] = field(default_factory=dict)
    probe_timings: ProbeTimings = field(default_factory=ProbeTimings)
    allow_surge: bool = True
    tls_secret_name: str | None = None
    allowed_source_namespaces: tuple[str, ...] = ()


def validate_project_slug(slug: str) -> str:
    normalized = slug.strip().lower()
    if not SLUG_PATTERN.match(normalized):
        raise PermanentDeploymentError(
            "INVALID_PROJECT_SLUG",
            f"Slug '{slug}' must be lowercase letters, numbers, or hyphens (1-32 chars)",
        )
    return normalized


def validate_image_digest_reference(
    image_ref: str,
    allowed_prefixes: tuple[str, ...],
) -> str:
    cleaned = image_ref.strip()
    if not DIGEST_PATTERN.match(cleaned):
        raise PermanentDeploymentError(
            "IMAGE_DIGEST_REQUIRED",
            "Image reference must include an immutable @sha256:<64-hex> digest",
        )
    if allowed_prefixes and not any(cleaned.startswith(prefix) for prefix in allowed_prefixes):
        raise PermanentDeploymentError(
            "IMAGE_REGISTRY_NOT_ALLOWED",
            f"Image '{cleaned}' is not under an allowlisted registry prefix",
        )
    return cleaned


def validate_container_port(port: int) -> int:
    if port < 1 or port > 65535:
        raise PermanentDeploymentError(
            "INVALID_CONTAINER_PORT",
            f"Container port {port} must be between 1 and 65535",
        )
    return port


def validate_http_path(path: str, field_name: str) -> str:
    cleaned = path.strip()
    if not cleaned.startswith("/") or " " in cleaned or ".." in cleaned:
        raise PermanentDeploymentError(
            "INVALID_HTTP_PATH",
            f"{field_name} '{path}' must be a clean absolute path starting with '/'",
        )
    return cleaned


def validate_env_key(key: str) -> str:
    cleaned = key.strip()
    if not ENV_KEY_PATTERN.match(cleaned):
        raise PermanentDeploymentError(
            "INVALID_ENV_KEY",
            f"Environment variable name '{key}' must match [A-Za-z_][A-Za-z0-9_]*",
        )
    return cleaned


def build_deterministic_namespace_name(
    project_slug: str,
    environment_id_short: str,
    kind: str,
    pr_number: int | None = None,
) -> str:
    """Build a stable Kubernetes namespace name (<= 63 chars, DNS-label safe)."""
    slug = validate_project_slug(project_slug)[:20].rstrip("-")
    suffix = f"pr-{pr_number}" if kind == "preview" and pr_number is not None else "prod"
    raw_name = f"gs-{slug}-{environment_id_short[:8].lower()}-{suffix}"
    return raw_name[:63].rstrip("-")


def build_deterministic_hostname(
    project_slug: str,
    base_domain: str,
    kind: str,
    pr_number: int | None = None,
) -> str:
    slug = validate_project_slug(project_slug)
    domain = base_domain.strip().lower().lstrip(".")
    if kind == "preview" and pr_number is not None:
        return f"{slug}-pr{pr_number}.{domain}"
    return f"{slug}.{domain}"


def build_ownership_labels(spec: DesiredWorkloadSpec) -> dict[str, str]:
    return {
        MANAGED_BY_LABEL: MANAGED_BY_VALUE,
        PROJECT_ID_LABEL: spec.project_id,
        ENVIRONMENT_ID_LABEL: spec.environment_id,
        ENVIRONMENT_KIND_LABEL: spec.environment_kind,
    }


def has_ghostship_ownership_labels(labels: dict[str, str] | None, environment_id: str) -> bool:
    """Safety guard: never modify or delete Kubernetes objects lacking GhostShip ownership."""
    if not labels:
        return False
    return (
        labels.get(MANAGED_BY_LABEL) == MANAGED_BY_VALUE
        and labels.get(ENVIRONMENT_ID_LABEL) == environment_id
    )


def build_selector_labels(environment_id: str) -> dict[str, str]:
    """Keep Service selector stable across revisions so rolling updates do not drop routing."""
    return {
        "app": APP_RESOURCE_NAME,
        ENVIRONMENT_ID_LABEL: environment_id,
    }


def build_namespace_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": spec.namespace,
            "labels": build_ownership_labels(spec),
            "annotations": {GENERATION_ANNOTATION: str(spec.generation)},
        },
    }


def build_resource_quota_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    max_pods_factor = max(1, spec.replicas)
    if spec.scaling_mode == "hpa":
        max_pods_factor = max(max_pods_factor, spec.hpa_max_replicas)
    max_pods_factor += ROLLOUT_HEADROOM_PODS
    cpu_limit_total = spec.cpu_limit_millicores * max_pods_factor
    memory_limit_total = spec.memory_limit_mib * max_pods_factor
    cpu_request_total = spec.cpu_request_millicores * max_pods_factor
    memory_request_total = spec.memory_request_mib * max_pods_factor

    return {
        "apiVersion": "v1",
        "kind": "ResourceQuota",
        "metadata": {
            "name": "env-quota",
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
        },
        "spec": {
            "hard": {
                "requests.cpu": f"{cpu_request_total}m",
                "requests.memory": f"{memory_request_total}Mi",
                "limits.cpu": f"{cpu_limit_total}m",
                "limits.memory": f"{memory_limit_total}Mi",
                "pods": str(max_pods_factor),
            }
        },
    }


def build_limit_range_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    """Set namespace default container requests/limits so no pod runs unbounded."""
    return {
        "apiVersion": "v1",
        "kind": "LimitRange",
        "metadata": {
            "name": "env-limits",
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
        },
        "spec": {
            "limits": [
                {
                    "type": "Container",
                    "defaultRequest": {
                        "cpu": f"{spec.cpu_request_millicores}m",
                        "memory": f"{spec.memory_request_mib}Mi",
                    },
                    "default": {
                        "cpu": f"{spec.cpu_limit_millicores}m",
                        "memory": f"{spec.memory_limit_mib}Mi",
                    },
                }
            ]
        },
    }


def build_network_policy_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    """Allow ingress only from Traefik/kube-system (and platform wake gateway) + same namespace."""
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {
            "name": "isolate-environment",
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
        },
        "spec": network_policy_spec(
            spec.allowed_source_namespaces if spec.environment_kind == "production" else ()
        ),
    }


def network_policy_spec(namespaces: tuple[str, ...]) -> dict[str, Any]:
    return {
        "podSelector": {},
        "policyTypes": ["Ingress"],
        "ingress": [
            {"from": [{"podSelector": {}}]},
            {
                "from": [
                    {
                        "namespaceSelector": {
                            "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
                        }
                    }
                ]
            },
            {
                "from": [
                    {
                        "namespaceSelector": {
                            "matchLabels": {"kubernetes.io/metadata.name": "gs-platform"}
                        }
                    }
                ]
            },
            *[
                {
                    "from": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {"kubernetes.io/metadata.name": namespace}
                            }
                        }
                    ],
                    "ports": [{"port": "http", "protocol": "TCP"}],
                }
                for namespace in namespaces
            ],
        ],
    }


def build_configmap_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    sanitized_data = {validate_env_key(k): str(v) for k, v in sorted(spec.config_env.items())}
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": CONFIGMAP_NAME,
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
            "annotations": {
                GENERATION_ANNOTATION: str(spec.generation),
                REVISION_ID_ANNOTATION: spec.revision_id,
            },
        },
        "data": sanitized_data,
    }


def build_secret_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    sanitized_data = {validate_env_key(k): str(v) for k, v in sorted(spec.secret_env.items())}
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "Opaque",
        "metadata": {
            "name": SECRET_NAME,
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
            "annotations": {
                GENERATION_ANNOTATION: str(spec.generation),
                REVISION_ID_ANNOTATION: spec.revision_id,
            },
        },
        "stringData": sanitized_data,
    }


def build_deployment_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    settings = spec.probe_timings
    validate_container_port(spec.container_port)
    validate_http_path(spec.ready_path, "ready_path")
    validate_http_path(spec.health_path, "health_path")

    ownership_labels = build_ownership_labels(spec)
    selector_labels = build_selector_labels(spec.environment_id)
    pod_labels = {**ownership_labels, **selector_labels}

    env_from: list[dict[str, Any]] = []
    if spec.config_env:
        env_from.append({"configMapRef": {"name": CONFIGMAP_NAME}})
    if spec.secret_env:
        env_from.append({"secretRef": {"name": SECRET_NAME}})

    deployment_spec: dict[str, Any] = {
        "revisionHistoryLimit": 3,
        "progressDeadlineSeconds": spec.rollout_timeout_seconds,
        "selector": {"matchLabels": selector_labels},
        "strategy": {
            "type": "RollingUpdate",
            "rollingUpdate": {
                "maxUnavailable": 0 if spec.allow_surge else 1,
                "maxSurge": 1 if spec.allow_surge else 0,
            },
        },
        "template": {
            "metadata": {
                "labels": pod_labels,
                "annotations": {
                    GENERATION_ANNOTATION: str(spec.generation),
                    REVISION_ID_ANNOTATION: spec.revision_id,
                },
            },
            "spec": {
                "automountServiceAccountToken": False,
                "enableServiceLinks": False,
                # Resolve dotted external hosts before trying inherited search domains.
                "dnsConfig": {"options": [{"name": "ndots", "value": "1"}]},
                "terminationGracePeriodSeconds": 10,
                "securityContext": {
                    "runAsNonRoot": True,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "containers": [
                    {
                        "name": "app",
                        "image": spec.image_ref,
                        "imagePullPolicy": "IfNotPresent",
                        "ports": [{"name": "http", "containerPort": spec.container_port}],
                        "envFrom": env_from,
                        "resources": {
                            "requests": {
                                "cpu": f"{spec.cpu_request_millicores}m",
                                "memory": f"{spec.memory_request_mib}Mi",
                            },
                            "limits": {
                                "cpu": f"{spec.cpu_limit_millicores}m",
                                "memory": f"{spec.memory_limit_mib}Mi",
                            },
                        },
                        "startupProbe": {
                            "httpGet": {"path": spec.health_path, "port": spec.container_port},
                            "periodSeconds": settings.startup_period_seconds,
                            "timeoutSeconds": settings.startup_timeout_seconds,
                            "failureThreshold": settings.startup_failure_threshold,
                        },
                        "readinessProbe": {
                            "httpGet": {"path": spec.ready_path, "port": spec.container_port},
                            "initialDelaySeconds": settings.readiness_initial_delay_seconds,
                            "periodSeconds": settings.readiness_period_seconds,
                            "timeoutSeconds": settings.readiness_timeout_seconds,
                            "failureThreshold": settings.readiness_failure_threshold,
                        },
                        "livenessProbe": {
                            "httpGet": {"path": spec.health_path, "port": spec.container_port},
                            "initialDelaySeconds": settings.liveness_initial_delay_seconds,
                            "periodSeconds": settings.liveness_period_seconds,
                            "timeoutSeconds": settings.liveness_timeout_seconds,
                            "failureThreshold": settings.liveness_failure_threshold,
                        },
                        "securityContext": {
                            "runAsNonRoot": True,
                            "allowPrivilegeEscalation": False,
                            "readOnlyRootFilesystem": False,
                            "capabilities": {"drop": ["ALL"]},
                        },
                    }
                ],
            },
        },
    }

    # ADR 005: when HPA owns replicas, omit spec.replicas so applies/reconciles never fight HPA.
    if spec.scaling_mode != "hpa":
        deployment_spec["replicas"] = spec.replicas

    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {
            "name": APP_RESOURCE_NAME,
            "namespace": spec.namespace,
            "labels": ownership_labels,
            "annotations": {
                GENERATION_ANNOTATION: str(spec.generation),
                REVISION_ID_ANNOTATION: spec.revision_id,
            },
        },
        "spec": deployment_spec,
    }


def build_service_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {
            "name": APP_RESOURCE_NAME,
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
        },
        "spec": {
            "type": "ClusterIP",
            "selector": build_selector_labels(spec.environment_id),
            "ports": [
                {
                    "name": "http",
                    "port": 80,
                    "targetPort": spec.container_port,
                    "protocol": "TCP",
                }
            ],
        },
    }


def build_wake_gateway_ingress_name(environment_id: str) -> str:
    return f"gs-wake-{environment_id[:8].lower()}"


def build_wake_gateway_ingress_manifest(
    spec: DesiredWorkloadSpec,
    *,
    wake_gateway_namespace: str = "gs-platform",
) -> dict[str, Any]:
    """Place Ghost Mode Ingress inside gs-platform so Traefik routes to Service/wake-gateway directly.

    Kubernetes Ingress backends must live in the same namespace as the Ingress object.
    """
    if not spec.wake_gateway_service_name or not spec.wake_gateway_port:
        raise PermanentDeploymentError(
            "WAKE_GATEWAY_CONFIG_MISSING",
            "wake_gateway_service_name and wake_gateway_port are required for hibernate mode",
        )
    ingress_spec: dict[str, Any] = {
        "ingressClassName": spec.ingress_class_name,
        "rules": [
            {
                "host": spec.hostname,
                "http": {
                    "paths": [
                        {
                            "path": "/",
                            "pathType": "Prefix",
                            "backend": {
                                "service": {
                                    "name": spec.wake_gateway_service_name,
                                    "port": {"number": spec.wake_gateway_port},
                                }
                            },
                        }
                    ]
                },
            }
        ],
    }
    if spec.tls_secret_name:
        ingress_spec["tls"] = [{"hosts": [spec.hostname], "secretName": spec.tls_secret_name}]
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "Ingress",
        "metadata": {
            "name": build_wake_gateway_ingress_name(spec.environment_id),
            "namespace": wake_gateway_namespace,
            "labels": build_ownership_labels(spec),
            "annotations": {GENERATION_ANNOTATION: str(spec.generation)},
        },
        "spec": ingress_spec,
    }


def build_ingress_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    """Route hostname directly to the app's ClusterIP Service (same namespace)."""
    ingress_spec: dict[str, Any] = {
        "ingressClassName": spec.ingress_class_name,
        "rules": [
            {
                "host": spec.hostname,
                "http": {
                    "paths": [
                        {
                            "path": "/",
                            "pathType": "Prefix",
                            "backend": {
                                "service": {
                                    "name": APP_RESOURCE_NAME,
                                    "port": {"number": 80},
                                }
                            },
                        }
                    ]
                },
            }
        ],
    }

    if spec.tls_secret_name:
        ingress_spec["tls"] = [{"hosts": [spec.hostname], "secretName": spec.tls_secret_name}]

    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "Ingress",
        "metadata": {
            "name": APP_RESOURCE_NAME,
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
            "annotations": {GENERATION_ANNOTATION: str(spec.generation)},
        },
        "spec": ingress_spec,
    }


def build_hpa_manifest(spec: DesiredWorkloadSpec) -> dict[str, Any]:
    """Build CPU-based autoscaling/v2 HPA (ADR 005: only valid when scaling_mode == 'hpa')."""
    if spec.scaling_mode != "hpa":
        raise PermanentDeploymentError(
            "HPA_MODE_REQUIRED",
            "Cannot build HPA manifest unless scaling_mode is 'hpa'",
        )
    if spec.cpu_request_millicores <= 0:
        raise PermanentDeploymentError(
            "CPU_REQUEST_REQUIRED_FOR_HPA",
            "CPU request must be > 0 millicores when enabling HPA",
        )

    return {
        "apiVersion": "autoscaling/v2",
        "kind": "HorizontalPodAutoscaler",
        "metadata": {
            "name": APP_RESOURCE_NAME,
            "namespace": spec.namespace,
            "labels": build_ownership_labels(spec),
        },
        "spec": {
            "scaleTargetRef": {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "name": APP_RESOURCE_NAME,
            },
            "minReplicas": spec.hpa_min_replicas,
            "maxReplicas": spec.hpa_max_replicas,
            "metrics": [
                {
                    "type": "Resource",
                    "resource": {
                        "name": "cpu",
                        "target": {
                            "type": "Utilization",
                            "averageUtilization": spec.hpa_target_cpu_percent,
                        },
                    },
                }
            ],
        },
    }

