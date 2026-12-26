import {
  GhostShipEnvironment,
  formatObservedEnvironmentStatus,
  formatRelativeTimestamp,
} from "@/lib/ghostship_api";

function formatDesiredState(state: string): string {
  return state.replaceAll("_", " ");
}

function formatDriftValue(value: unknown): string {
  if (value === null || value === undefined) return "Missing";
  if (typeof value === "string") return value;
  return JSON.stringify(value);
}

export function EnvironmentState({ environment }: { environment: GhostShipEnvironment }) {
  const hasObservation = environment.last_observed_at !== null;
  const hasDrift = environment.drift_summary.length > 0;

  let comparison = "Waiting for first observation";
  if (environment.observation_stale) comparison = "Observation is stale";
  else if (hasDrift) comparison = `${environment.drift_summary.length} drift field${environment.drift_summary.length === 1 ? "" : "s"}`;
  else if (hasObservation && environment.observed_generation < environment.desired_generation) comparison = "Newer desired generation pending";
  else if (hasObservation) comparison = "No owned-field drift detected";

  return (
    <section className="bento-tile tile-glass space-y-4 p-6 md:col-span-3" aria-label="Desired and observed state">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-medium text-[#ebf5f7]">Desired and observed state</h2>
          <p className="mt-1 text-xs text-muted">{comparison}</p>
        </div>
        <span className="text-xs text-subtle">
          Last observed: {formatRelativeTimestamp(environment.last_observed_at)}
        </span>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="bento-inset space-y-2 p-4 text-xs">
          <div className="text-muted">Desired</div>
          <div className="text-base capitalize text-[#ebf5f7]">{formatDesiredState(environment.desired_state)}</div>
          <div className="font-mono text-subtle">Generation {environment.desired_generation}</div>
        </div>
        <div className="bento-inset space-y-2 p-4 text-xs">
          <div className="text-muted">Last observation</div>
          <div className="text-base text-[#ebf5f7]">
            {hasObservation
              ? formatObservedEnvironmentStatus(environment.observed_status, environment.observation_stale)
              : "Not observed yet"}
          </div>
          <div className="font-mono text-subtle">Generation {environment.observed_generation}</div>
        </div>
      </div>
      {hasDrift && (
        <div className="space-y-2 text-xs">
          <h3 className="font-medium text-[#edd0ad]">Owned fields with drift</h3>
          <div className="grid gap-2 sm:grid-cols-2">
            {environment.drift_summary.map((item, index) => (
              <div key={`${item.field}-${index}`} className="bento-inset space-y-1 p-3">
                <div className="font-mono text-[#ebf5f7]">{item.field}</div>
                <div className="break-all text-muted">Desired: {formatDriftValue(item.desired)}</div>
                <div className="break-all text-muted">Observed: {formatDriftValue(item.actual)}</div>
                <div className="capitalize text-[#edd0ad]">{item.severity}</div>
              </div>
            ))}
          </div>
          <p className="text-subtle">
            {environment.auto_repair_drift
              ? "Auto-repair is enabled. Reconciliation will queue a repair."
              : "Auto-repair is off. Enable it in Settings or redeploy to restore these fields."}
          </p>
        </div>
      )}
    </section>
  );
}
