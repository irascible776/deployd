"""Placement strategy interface (F2/F18): single-cluster today, multi-server ready later."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClusterNodeCandidate:
    name: str
    available_cpu_millicores: int
    available_memory_mib: int


def select_target_cluster(
    candidates: list[ClusterNodeCandidate],
    *,
    required_cpu_millicores: int,
    required_memory_mib: int,
    strategy: str = "least_allocated",
    round_robin_index: int = 0,
) -> ClusterNodeCandidate | None:
    """Choose an eligible cluster/server using the requested placement strategy."""
    eligible = [
        node
        for node in candidates
        if node.available_cpu_millicores >= required_cpu_millicores
        and node.available_memory_mib >= required_memory_mib
    ]
    if not eligible:
        return None

    if strategy == "round_robin":
        return eligible[round_robin_index % len(eligible)]
    if strategy == "best_fit":
        # Pick the eligible node leaving the least free memory (reduces fragmentation).
        return min(eligible, key=lambda node: (node.available_memory_mib, node.name))

    # Default: least_allocated (pick the node with the most free memory headroom).
    return max(eligible, key=lambda node: (node.available_memory_mib, node.name))

