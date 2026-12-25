"use client";

import { formatObservedEnvironmentStatus } from "@/lib/ghostship_api";

interface StatusBadgeProps {
  status: string;
  stale?: boolean;
}

export function StatusBadge({ status, stale = false }: StatusBadgeProps) {
  let background = "rgba(255, 255, 255, 0.10)";
  let color = "#c8dade";

  if (status === "running" || status === "active" || status === "succeeded") {
    background = "rgba(130, 210, 190, 0.18)";
    color = "#a7e3d4";
  } else if (
    status === "updating" ||
    status === "deploying" ||
    status === "verifying" ||
    status === "waking"
  ) {
    background = "rgba(144, 178, 220, 0.20)";
    color = "#bfd6f2";
  } else if (
    status === "sleeping" ||
    status === "stopped" ||
    status === "queued" ||
    status === "pending"
  ) {
    background = "rgba(232, 190, 140, 0.18)";
    color = "#edd0ad";
  } else if (
    status === "failed" ||
    status === "degraded" ||
    status === "rollback_failed" ||
    status === "dead_letter" ||
    status === "rolled_back"
  ) {
    background = "rgba(232, 135, 140, 0.20)";
    color = "#f0b6b8";
  }

  return (
    <span
      className="inline-flex shrink-0 items-center rounded-full px-3 py-1 text-xs font-medium"
      style={{ background, color }}
    >
      {formatObservedEnvironmentStatus(status, stale)}
    </span>
  );
}
