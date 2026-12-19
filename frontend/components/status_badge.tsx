"use client";

import { formatObservedEnvironmentStatus } from "@/lib/ghostship_api";

interface StatusBadgeProps {
  status: string;
  stale?: boolean;
}

export function StatusBadge({ status, stale = false }: StatusBadgeProps) {
  let colorClasses = "bg-slate-800 text-slate-200 border-slate-700";

  if (status === "running" || status === "active" || status === "succeeded") {
    colorClasses = "bg-emerald-950/70 text-emerald-300 border-emerald-700/60";
  } else if (status === "updating" || status === "deploying" || status === "verifying" || status === "waking") {
    colorClasses = "bg-cyan-950/70 text-cyan-300 border-cyan-700/60";
  } else if (status === "sleeping" || status === "stopped" || status === "queued" || status === "pending") {
    colorClasses = "bg-amber-950/70 text-amber-200 border-amber-700/60";
  } else if (
    status === "failed" ||
    status === "degraded" ||
    status === "rollback_failed" ||
    status === "dead_letter"
  ) {
    colorClasses = "bg-rose-950/70 text-rose-300 border-rose-700/60";
  }

  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${colorClasses}`}>
      {formatObservedEnvironmentStatus(status, stale)}
    </span>
  );
}

