"""Thin typed wrapper over the official Kubernetes Python SDK (no kubectl shelling out).

Includes ownership-label safety checks before modifying or deleting any object,
and classifies Kubernetes API errors into transient vs. permanent errors.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from kubernetes import client as k8s_client
from kubernetes import config as k8s_config
from kubernetes.client.exceptions import ApiException

from app.errors import PermanentDeploymentError, TransientInfrastructureError
from app.orchestrator.manifest_builder import (
    APP_RESOURCE_NAME,
    CONFIGMAP_NAME,
    ENVIRONMENT_ID_LABEL,
    MANAGED_BY_LABEL,
    SECRET_NAME,
    has_ghostship_ownership_labels,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ObservedDeploymentState:
    exists: bool
    namespace: str
    labels: dict[str, str] = field(default_factory=dict)
    annotations: dict[str, str] = field(default_factory=dict)
    metadata_generation: int = 0
    observed_generation: int = 0
    spec_replicas: int | None = None
    total_replicas: int = 0
    updated_replicas: int = 0
    ready_replicas: int = 0
    available_replicas: int = 0
    unavailable_replicas: int = 0
    image_ref: str | None = None
    container_port: int | None = None
    ready_path: str | None = None
    cpu_request_millicores: int | None = None
    cpu_limit_millicores: int | None = None
    memory_request_mib: int | None = None
    memory_limit_mib: int | None = None
    ready_endpoint_count: int = 0
    service_status: str = "owned"
    pod_failure_reasons: list[str] = field(default_factory=list)


def parse_cpu_to_millicores(raw: str | None) -> int | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.endswith("m"):
        return int(cleaned[:-1])
    return int(float(cleaned) * 1000)


def parse_memory_to_mib(raw: str | None) -> int | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.endswith("Mi"):
        return int(float(cleaned[:-2]))
    if cleaned.endswith("Gi"):
        return int(float(cleaned[:-2]) * 1024)
    if cleaned.endswith("Ki"):
        return int(float(cleaned[:-2]) / 1024)
    return int(float(cleaned) / (1024 * 1024))


def classify_kubernetes_api_exception(error: ApiException, action: str) -> Exception:
    status_code = int(error.status or 0)
    message = f"Kubernetes API error during {action} (HTTP {status_code}): {error.reason}"
    if status_code in (408, 409, 429) or status_code >= 500 or status_code == 0:
        return TransientInfrastructureError(f"K8S_TRANSIENT_{status_code}", message)
    return PermanentDeploymentError(f"K8S_PERMANENT_{status_code}", message)


class KubernetesClientAdapter:
    def __init__(self, *, kubeconfig_path: str = "", kube_context: str = "") -> None:
        if kubeconfig_path:
            k8s_config.load_kube_config(
                config_file=kubeconfig_path,
                context=kube_context or None,
            )
        else:
            try:
                k8s_config.load_incluster_config()
            except k8s_config.ConfigException:
                k8s_config.load_kube_config(context=kube_context or None)

        self.core_api = k8s_client.CoreV1Api()
        self.apps_api = k8s_client.AppsV1Api()
        self.networking_api = k8s_client.NetworkingV1Api()
        self.autoscaling_api = k8s_client.AutoscalingV2Api()

    def ensure_namespace(self, manifest: dict[str, Any], environment_id: str) -> None:
        name = manifest["metadata"]["name"]
        try:
            existing = self.core_api.read_namespace(name=name)
            if not has_ghostship_ownership_labels(existing.metadata.labels, environment_id):
                raise PermanentDeploymentError(
                    "FOREIGN_NAMESPACE_CONFLICT",
                    f"Namespace '{name}' exists without GhostShip ownership labels",
                )
            self.core_api.patch_namespace(name=name, body=manifest)
        except ApiException as error:
            if error.status == 404:
                self.core_api.create_namespace(body=manifest)
                return
            raise classify_kubernetes_api_exception(error, f"ensure_namespace({name})") from error

    def apply_namespaced_object(
        self,
        *,
        kind: str,
        namespace: str,
        name: str,
        manifest: dict[str, Any],
        environment_id: str,
    ) -> None:
        """Create or patch a GhostShip-owned object; refuse to overwrite foreign resources."""
        try:
            existing_labels = self._read_existing_labels(kind, namespace, name)
            if existing_labels is None:
                self._create_object(kind, namespace, manifest)
                return
            if not has_ghostship_ownership_labels(existing_labels, environment_id):
                raise PermanentDeploymentError(
                    "FOREIGN_RESOURCE_CONFLICT",
                    f"{kind} '{name}' in '{namespace}' lacks GhostShip ownership labels",
                )
            self._patch_object(kind, namespace, name, manifest)
        except ApiException as error:
            raise classify_kubernetes_api_exception(
                error, f"apply_{kind.lower()}({namespace}/{name})"
            ) from error

    def delete_ingress_if_owned(self, namespace: str, name: str, environment_id: str) -> None:
        try:
            existing = self.networking_api.read_namespaced_ingress(name=name, namespace=namespace)
        except ApiException as error:
            if error.status == 404:
                return
            raise classify_kubernetes_api_exception(
                error, f"read_ingress({namespace}/{name})"
            ) from error

        if not has_ghostship_ownership_labels(existing.metadata.labels, environment_id):
            raise PermanentDeploymentError(
                "FOREIGN_RESOURCE_CONFLICT",
                f"Ingress '{name}' in '{namespace}' lacks GhostShip ownership labels",
            )
        try:
            self.networking_api.delete_namespaced_ingress(name=name, namespace=namespace)
        except ApiException as error:
            if error.status == 404:
                return
            raise classify_kubernetes_api_exception(
                error, f"delete_ingress({namespace}/{name})"
            ) from error

    def delete_hpa_if_owned(self, namespace: str, environment_id: str) -> None:
        try:
            existing = self.autoscaling_api.read_namespaced_horizontal_pod_autoscaler(
                name=APP_RESOURCE_NAME, namespace=namespace
            )
        except ApiException as error:
            if error.status == 404:
                return
            raise classify_kubernetes_api_exception(error, f"read_hpa({namespace})") from error

        if not has_ghostship_ownership_labels(existing.metadata.labels, environment_id):
            raise PermanentDeploymentError(
                "FOREIGN_RESOURCE_CONFLICT",
                f"HPA in '{namespace}' lacks GhostShip ownership labels",
            )
        try:
            self.autoscaling_api.delete_namespaced_horizontal_pod_autoscaler(
                name=APP_RESOURCE_NAME, namespace=namespace
            )
        except ApiException as error:
            if error.status == 404:
                return
            raise classify_kubernetes_api_exception(error, f"delete_hpa({namespace})") from error

    def scale_deployment_replicas(
        self,
        namespace: str,
        environment_id: str,
        replicas: int,
    ) -> None:
        try:
            existing = self.apps_api.read_namespaced_deployment(
                name=APP_RESOURCE_NAME, namespace=namespace
            )
        except ApiException as error:
            raise classify_kubernetes_api_exception(
                error, f"read_deployment({namespace})"
            ) from error

        if not has_ghostship_ownership_labels(existing.metadata.labels, environment_id):
            raise PermanentDeploymentError(
                "FOREIGN_RESOURCE_CONFLICT",
                f"Deployment in '{namespace}' lacks GhostShip ownership labels",
            )
        try:
            self.apps_api.patch_namespaced_deployment_scale(
                name=APP_RESOURCE_NAME,
                namespace=namespace,
                body={"spec": {"replicas": replicas}},
            )
        except ApiException as error:
            raise classify_kubernetes_api_exception(
                error, f"scale_deployment({namespace}, {replicas})"
            ) from error

    def delete_owned_namespace(self, namespace: str, environment_id: str) -> bool:
        """Delete namespace only if GhostShip ownership labels match. Returns True if deleted."""
        try:
            existing = self.core_api.read_namespace(name=namespace)
        except ApiException as error:
            if error.status == 404:
                return False
            raise classify_kubernetes_api_exception(
                error, f"read_namespace({namespace})"
            ) from error

        if not has_ghostship_ownership_labels(existing.metadata.labels, environment_id):
            raise PermanentDeploymentError(
                "FOREIGN_NAMESPACE_CONFLICT",
                f"Refusing to delete namespace '{namespace}' without matching ownership labels",
            )
        try:
            self.core_api.delete_namespace(name=namespace)
            return True
        except ApiException as error:
            if error.status == 404:
                return False
            raise classify_kubernetes_api_exception(
                error, f"delete_namespace({namespace})"
            ) from error

    def observe_deployment_state(self, namespace: str) -> ObservedDeploymentState:
        """Read actual Deployment, Service endpoints, and Pod failure reasons."""
        try:
            deployment = self.apps_api.read_namespaced_deployment(
                name=APP_RESOURCE_NAME, namespace=namespace
            )
        except ApiException as error:
            if error.status == 404:
                return ObservedDeploymentState(exists=False, namespace=namespace)
            raise classify_kubernetes_api_exception(
                error, f"observe_deployment({namespace})"
            ) from error

        container = deployment.spec.template.spec.containers[0]
        resources = container.resources
        requests = resources.requests if resources and resources.requests else {}
        limits = resources.limits if resources and resources.limits else {}
        container_port = container.ports[0].container_port if container.ports else None
        ready_path = None
        if container.readiness_probe and container.readiness_probe.http_get:
            ready_path = container.readiness_probe.http_get.path

        service_status = "owned"
        try:
            service = self.core_api.read_namespaced_service(APP_RESOURCE_NAME, namespace)
            owner = (deployment.metadata.labels or {}).get(ENVIRONMENT_ID_LABEL)
            if not owner or not has_ghostship_ownership_labels(service.metadata.labels, owner):
                service_status = "foreign"
        except ApiException as error:
            if error.status != 404:
                raise classify_kubernetes_api_exception(error, "observe_service") from error
            service_status = "missing"

        ready_endpoints = self._count_ready_endpoints(namespace)
        failure_reasons = self._collect_pod_failure_reasons(namespace)
        for condition in deployment.status.conditions or []:
            if condition.type == "ReplicaFailure" and condition.status == "True":
                if "quota" in (condition.message or "").lower():
                    failure_reasons.insert(0, "Pod quota exceeded. Check surge capacity and draining pods.")
                else:
                    failure_reasons.insert(0, "Replica creation failed. Check namespace events and resource limits.")

        return ObservedDeploymentState(
            exists=True,
            namespace=namespace,
            labels=dict(deployment.metadata.labels or {}),
            annotations=dict(deployment.metadata.annotations or {}),
            metadata_generation=int(deployment.metadata.generation or 0),
            observed_generation=int(deployment.status.observed_generation or 0),
            spec_replicas=deployment.spec.replicas,
            total_replicas=int(deployment.status.replicas or 0),
            updated_replicas=int(deployment.status.updated_replicas or 0),
            ready_replicas=int(deployment.status.ready_replicas or 0),
            available_replicas=int(deployment.status.available_replicas or 0),
            unavailable_replicas=int(deployment.status.unavailable_replicas or 0),
            image_ref=container.image,
            container_port=container_port,
            ready_path=ready_path,
            cpu_request_millicores=parse_cpu_to_millicores(requests.get("cpu")),
            cpu_limit_millicores=parse_cpu_to_millicores(limits.get("cpu")),
            memory_request_mib=parse_memory_to_mib(requests.get("memory")),
            memory_limit_mib=parse_memory_to_mib(limits.get("memory")),
            service_status=service_status,
            ready_endpoint_count=ready_endpoints,
            pod_failure_reasons=failure_reasons,
        )

    def list_pods_in_namespace(self, namespace: str) -> list[str]:
        try:
            pod_list = self.core_api.list_namespaced_pod(namespace=namespace)
            return [pod.metadata.name for pod in pod_list.items if pod.metadata.name]
        except ApiException as error:
            if error.status == 404:
                return []
            raise classify_kubernetes_api_exception(error, f"list_pods({namespace})") from error

    def list_owned_namespaces(self) -> list[tuple[str, str]]:
        """Return list of (namespace_name, environment_id) for all GhostShip-owned namespaces."""
        try:
            ns_list = self.core_api.list_namespace(label_selector=f"{MANAGED_BY_LABEL}=ghostship")
            items: list[tuple[str, str]] = []
            for ns in ns_list.items:
                labels = ns.metadata.labels or {}
                env_id = labels.get(ENVIRONMENT_ID_LABEL, "")
                if ns.metadata.name and env_id:
                    items.append((ns.metadata.name, env_id))
            return items
        except ApiException as error:
            raise classify_kubernetes_api_exception(error, "list_owned_namespaces") from error

    def read_pod_logs(
        self,
        namespace: str,
        pod_name: str,
        *,
        container_name: str = "app",
        tail_lines: int = 200,
        previous: bool = False,
    ) -> list[str]:
        try:
            raw = self.core_api.read_namespaced_pod_log(
                name=pod_name,
                namespace=namespace,
                container=container_name,
                tail_lines=tail_lines,
                timestamps=True,
                previous=previous,
            )
            return raw.splitlines()
        except ApiException as error:
            if error.status in (400, 404):
                return []
            raise classify_kubernetes_api_exception(
                error, f"read_pod_logs({namespace}/{pod_name})"
            ) from error

    def check_hpa_exists(self, namespace: str) -> bool:
        try:
            self.autoscaling_api.read_namespaced_horizontal_pod_autoscaler(
                name=APP_RESOURCE_NAME, namespace=namespace
            )
            return True
        except ApiException as error:
            if error.status == 404:
                return False
            raise classify_kubernetes_api_exception(error, f"read_hpa({namespace})") from error

    def _count_ready_endpoints(self, namespace: str) -> int:
        try:
            endpoints = self.core_api.read_namespaced_endpoints(
                name=APP_RESOURCE_NAME, namespace=namespace
            )
        except ApiException as error:
            if error.status == 404:
                return 0
            raise classify_kubernetes_api_exception(
                error, f"read_endpoints({namespace})"
            ) from error

        count = 0
        for subset in endpoints.subsets or []:
            count += len(subset.addresses or [])
        return count

    def _collect_pod_failure_reasons(self, namespace: str) -> list[str]:
        reasons: list[str] = []
        try:
            pod_list = self.core_api.list_namespaced_pod(namespace=namespace)
        except ApiException:
            return reasons

        for pod in pod_list.items:
            if pod.status.phase in ("Failed", "Succeeded"):
                continue
            if pod.metadata.deletion_timestamp:
                reasons.append(f"{pod.metadata.name}: draining, may still consume quota")
                continue
            for status in pod.status.container_statuses or []:
                if not status.ready and status.last_state and status.last_state.terminated:
                    exit_reason = status.last_state.terminated.reason
                    if exit_reason == "OOMKilled":
                        reasons.append(f"{pod.metadata.name}: OOMKilled, check the memory limit")
                if status.state and status.state.waiting and status.state.waiting.reason:
                    waiting_reason = status.state.waiting.reason
                    if waiting_reason not in ("ContainerCreating", "PodInitializing"):
                        hint = {
                            "ImagePullBackOff": "Check image digest and registry access",
                            "ErrImagePull": "Check image digest and registry access",
                            "CreateContainerConfigError": "Check required ConfigMaps and Secrets",
                            "CrashLoopBackOff": "Check startup logs and exit code",
                        }.get(waiting_reason, "Check pod events")
                        reasons.append(f"{pod.metadata.name}: {waiting_reason}. {hint}")
                elif not status.ready and status.restart_count and status.restart_count > 0:
                    reasons.append(f"{pod.metadata.name}: unready restarts={status.restart_count}")
            for condition in pod.status.conditions or []:
                if condition.type == "Ready" and condition.status == "False" and condition.message:
                    reasons.append(f"{pod.metadata.name}: {condition.message}")
        return reasons[:10]

    def observe_network_policy(self, namespace: str) -> dict[str, Any] | None:
        try:
            policy = self.networking_api.read_namespaced_network_policy(
                name="isolate-environment", namespace=namespace
            )
            return self.networking_api.api_client.sanitize_for_serialization(policy)
        except ApiException as error:
            if error.status == 404:
                return None
            raise classify_kubernetes_api_exception(error, "read_network_policy") from error

    def _read_existing_labels(self, kind: str, namespace: str, name: str) -> dict[str, str] | None:
        try:
            if kind == "ConfigMap":
                obj = self.core_api.read_namespaced_config_map(name=name, namespace=namespace)
            elif kind == "Secret":
                obj = self.core_api.read_namespaced_secret(name=name, namespace=namespace)
            elif kind == "Deployment":
                obj = self.apps_api.read_namespaced_deployment(name=name, namespace=namespace)
            elif kind == "Service":
                obj = self.core_api.read_namespaced_service(name=name, namespace=namespace)
            elif kind == "Ingress":
                obj = self.networking_api.read_namespaced_ingress(name=name, namespace=namespace)
            elif kind == "ResourceQuota":
                obj = self.core_api.read_namespaced_resource_quota(name=name, namespace=namespace)
            elif kind == "LimitRange":
                obj = self.core_api.read_namespaced_limit_range(name=name, namespace=namespace)
            elif kind == "NetworkPolicy":
                obj = self.networking_api.read_namespaced_network_policy(
                    name=name, namespace=namespace
                )
            elif kind == "HorizontalPodAutoscaler":
                obj = self.autoscaling_api.read_namespaced_horizontal_pod_autoscaler(
                    name=name, namespace=namespace
                )
            else:
                raise PermanentDeploymentError("UNSUPPORTED_KIND", f"Unsupported kind: {kind}")
            return dict(obj.metadata.labels or {})
        except ApiException as error:
            if error.status == 404:
                return None
            raise

    def _create_object(self, kind: str, namespace: str, body: dict[str, Any]) -> None:
        if kind == "ConfigMap":
            self.core_api.create_namespaced_config_map(namespace=namespace, body=body)
        elif kind == "Secret":
            self.core_api.create_namespaced_secret(namespace=namespace, body=body)
        elif kind == "Deployment":
            self.apps_api.create_namespaced_deployment(namespace=namespace, body=body)
        elif kind == "Service":
            self.core_api.create_namespaced_service(namespace=namespace, body=body)
        elif kind == "Ingress":
            self.networking_api.create_namespaced_ingress(namespace=namespace, body=body)
        elif kind == "ResourceQuota":
            self.core_api.create_namespaced_resource_quota(namespace=namespace, body=body)
        elif kind == "LimitRange":
            self.core_api.create_namespaced_limit_range(namespace=namespace, body=body)
        elif kind == "NetworkPolicy":
            self.networking_api.create_namespaced_network_policy(namespace=namespace, body=body)
        elif kind == "HorizontalPodAutoscaler":
            self.autoscaling_api.create_namespaced_horizontal_pod_autoscaler(
                namespace=namespace, body=body
            )

    def _patch_object(self, kind: str, namespace: str, name: str, body: dict[str, Any]) -> None:
        if kind == "ConfigMap":
            self.core_api.replace_namespaced_config_map(name=name, namespace=namespace, body=body)
        elif kind == "Secret":
            self.core_api.replace_namespaced_secret(name=name, namespace=namespace, body=body)
        elif kind == "Deployment":
            self.apps_api.patch_namespaced_deployment(name=name, namespace=namespace, body=body)
        elif kind == "Service":
            self.core_api.patch_namespaced_service(name=name, namespace=namespace, body=body)
        elif kind == "Ingress":
            self.networking_api.patch_namespaced_ingress(name=name, namespace=namespace, body=body)
        elif kind == "ResourceQuota":
            self.core_api.patch_namespaced_resource_quota(name=name, namespace=namespace, body=body)
        elif kind == "LimitRange":
            self.core_api.patch_namespaced_limit_range(name=name, namespace=namespace, body=body)
        elif kind == "NetworkPolicy":
            self.networking_api.patch_namespaced_network_policy(
                name=name, namespace=namespace, body=body
            )
        elif kind == "HorizontalPodAutoscaler":
            self.autoscaling_api.patch_namespaced_horizontal_pod_autoscaler(
                name=name, namespace=namespace, body=body
            )
        else:
            logger.warning("Unknown patch kind %s for %s/%s", kind, namespace, name)


__all__ = [
    "CONFIGMAP_NAME",
    "KubernetesClientAdapter",
    "ObservedDeploymentState",
    "SECRET_NAME",
    "parse_cpu_to_millicores",
    "parse_memory_to_mib",
]
