"""Pure owned-field drift detector (F8): ignores server-defaulted and HPA-managed fields."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.orchestrator.kubernetes_client import ObservedDeploymentState
from app.orchestrator.manifest_builder import has_ghostship_ownership_labels


@dataclass(frozen=True)
class DriftItem:
    field: str
    desired: Any
    actual: Any
    severity: str = "warning"

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "desired": self.desired,
            "actual": self.actual,
            "severity": self.severity,
        }


def detect_deployment_drift(
    *,
    environment_id: str,
    desired_state: str,
    desired_image_ref: str | None,
    desired_replicas: int,
    desired_container_port: int,
    desired_ready_path: str,
    desired_cpu_request_millicores: int,
    desired_cpu_limit_millicores: int,
    desired_memory_request_mib: int,
    desired_memory_limit_mib: int,
    scaling_mode: str,
    observed: ObservedDeploymentState,
) -> list[DriftItem]:
    """Compare only GhostShip-owned fields between DB intent and actual K8s Deployment."""
    drifts: list[DriftItem] = []

    if desired_state == "deleted":
        if observed.exists and has_ghostship_ownership_labels(observed.labels, environment_id):
            drifts.append(
                DriftItem(
                    field="existence",
                    desired="absent",
                    actual="present",
                    severity="critical",
                )
            )
        return drifts

    if observed.service_status == "foreign":
        drifts.append(DriftItem("ownership_labels", "owned service", "foreign service", "critical"))
    elif observed.service_status == "missing":
        drifts.append(DriftItem("service", "present", "missing", "critical"))

    if not observed.exists:
        if desired_state in ("running", "sleeping", "stopped") and desired_image_ref:
            drifts.append(
                DriftItem(
                    field="existence",
                    desired="present",
                    actual="missing",
                    severity="critical",
                )
            )
        return drifts

    # Safety boundary: never treat or overwrite an unlabeled foreign resource as our own drift.
    if not has_ghostship_ownership_labels(observed.labels, environment_id):
        drifts.append(
            DriftItem(
                field="ownership_labels",
                desired="ghostship",
                actual="foreign_unlabeled",
                severity="critical",
            )
        )
        return drifts

    if desired_image_ref and observed.image_ref != desired_image_ref:
        drifts.append(
            DriftItem(
                field="image_ref",
                desired=desired_image_ref,
                actual=observed.image_ref,
                severity="critical",
            )
        )

    # ADR 005: never fight Kubernetes HPA over replicas!
    if scaling_mode != "hpa":
        expected_replicas = 0 if desired_state in ("stopped", "sleeping") else desired_replicas
        if observed.spec_replicas != expected_replicas:
            drifts.append(
                DriftItem(
                    field="replicas",
                    desired=expected_replicas,
                    actual=observed.spec_replicas,
                    severity="warning",
                )
            )

    if observed.container_port != desired_container_port:
        drifts.append(
            DriftItem(
                field="container_port",
                desired=desired_container_port,
                actual=observed.container_port,
                severity="warning",
            )
        )

    if observed.ready_path != desired_ready_path:
        drifts.append(
            DriftItem(
                field="ready_path",
                desired=desired_ready_path,
                actual=observed.ready_path,
                severity="warning",
            )
        )

    if observed.cpu_request_millicores != desired_cpu_request_millicores:
        drifts.append(
            DriftItem(
                field="cpu_request_millicores",
                desired=desired_cpu_request_millicores,
                actual=observed.cpu_request_millicores,
                severity="warning",
            )
        )

    if observed.cpu_limit_millicores != desired_cpu_limit_millicores:
        drifts.append(
            DriftItem(
                field="cpu_limit_millicores",
                desired=desired_cpu_limit_millicores,
                actual=observed.cpu_limit_millicores,
                severity="warning",
            )
        )

    if observed.memory_request_mib != desired_memory_request_mib:
        drifts.append(
            DriftItem(
                field="memory_request_mib",
                desired=desired_memory_request_mib,
                actual=observed.memory_request_mib,
                severity="warning",
            )
        )

    if observed.memory_limit_mib != desired_memory_limit_mib:
        drifts.append(
            DriftItem(
                field="memory_limit_mib",
                desired=desired_memory_limit_mib,
                actual=observed.memory_limit_mib,
                severity="warning",
            )
        )

    return drifts

