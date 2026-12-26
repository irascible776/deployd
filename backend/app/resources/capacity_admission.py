"""Basic CPU and memory admission checks with rolling-update surge headroom (F2)."""

from __future__ import annotations

from dataclasses import dataclass

from app.errors import PermanentDeploymentError


@dataclass(frozen=True)
class ClusterCapacityBudget:
    total_cpu_millicores: int
    total_memory_mib: int
    platform_reserve_cpu_millicores: int
    platform_reserve_memory_mib: int

    @property
    def allocatable_cpu_millicores(self) -> int:
        return max(0, self.total_cpu_millicores - self.platform_reserve_cpu_millicores)

    @property
    def allocatable_memory_mib(self) -> int:
        return max(0, self.total_memory_mib - self.platform_reserve_memory_mib)


@dataclass(frozen=True)
class EnvironmentResourceRequest:
    cpu_request_millicores: int
    cpu_limit_millicores: int
    memory_request_mib: int
    memory_limit_mib: int
    replicas: int
    include_rolling_surge: bool = True


@dataclass(frozen=True)
class AdmissionDecision:
    admitted: bool
    required_cpu_millicores: int
    required_memory_mib: int
    available_cpu_millicores: int
    available_memory_mib: int
    reason: str


# One surge pod plus one failed/old pod still charged until termination.
ROLLOUT_HEADROOM_PODS = 2


def calculate_required_resources_for_environment(
    request: EnvironmentResourceRequest,
) -> tuple[int, int]:
    """Compute CPU/RAM reservation including surge and drain headroom when rolling updates are enabled."""
    pod_count = max(0, request.replicas)
    if pod_count > 0 and request.include_rolling_surge:
        pod_count += ROLLOUT_HEADROOM_PODS
    return (
        pod_count * max(0, request.cpu_request_millicores),
        pod_count * max(0, request.memory_request_mib),
    )


def validate_resource_bounds(request: EnvironmentResourceRequest) -> None:
    if request.cpu_request_millicores < 0 or request.cpu_limit_millicores <= 0:
        raise PermanentDeploymentError(
            "INVALID_CPU_RESOURCES",
            "CPU request must be >= 0 and CPU limit must be > 0 millicores",
        )
    if request.cpu_request_millicores > request.cpu_limit_millicores:
        raise PermanentDeploymentError(
            "INVALID_CPU_RESOURCES",
            "CPU request cannot exceed CPU limit",
        )
    if request.memory_request_mib < 0 or request.memory_limit_mib <= 0:
        raise PermanentDeploymentError(
            "INVALID_MEMORY_RESOURCES",
            "Memory request must be >= 0 and memory limit must be > 0 MiB",
        )
    if request.memory_request_mib > request.memory_limit_mib:
        raise PermanentDeploymentError(
            "INVALID_MEMORY_RESOURCES",
            "Memory request cannot exceed memory limit",
        )


def check_capacity_admission(
    budget: ClusterCapacityBudget,
    *,
    other_reserved_cpu_millicores: int,
    other_reserved_memory_mib: int,
    request: EnvironmentResourceRequest,
) -> AdmissionDecision:
    """Check whether adding/updating this environment fits within allocatable cluster capacity."""
    validate_resource_bounds(request)

    required_cpu, required_mem = calculate_required_resources_for_environment(request)
    available_cpu = max(0, budget.allocatable_cpu_millicores - other_reserved_cpu_millicores)
    available_mem = max(0, budget.allocatable_memory_mib - other_reserved_memory_mib)

    if required_cpu > available_cpu:
        return AdmissionDecision(
            admitted=False,
            required_cpu_millicores=required_cpu,
            required_memory_mib=required_mem,
            available_cpu_millicores=available_cpu,
            available_memory_mib=available_mem,
            reason=(
                f"Insufficient CPU headroom: need {required_cpu}m "
                f"(including surge and drain), only {available_cpu}m available"
            ),
        )

    if required_mem > available_mem:
        return AdmissionDecision(
            admitted=False,
            required_cpu_millicores=required_cpu,
            required_memory_mib=required_mem,
            available_cpu_millicores=available_cpu,
            available_memory_mib=available_mem,
            reason=(
                f"Insufficient memory headroom: need {required_mem}Mi "
                f"(including surge and drain), only {available_mem}Mi available"
            ),
        )

    return AdmissionDecision(
        admitted=True,
        required_cpu_millicores=required_cpu,
        required_memory_mib=required_mem,
        available_cpu_millicores=available_cpu,
        available_memory_mib=available_mem,
        reason="admitted",
    )

