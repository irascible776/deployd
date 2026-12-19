"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  EnvironmentMetricsSummary,
  EnvironmentVariableRow,
  GhostShipDeployment,
  GhostShipEnvironment,
  GhostShipRevision,
  requestGhostShipApi,
} from "@/lib/ghostship_api";
import { StatusBadge } from "@/components/status_badge";
import { LiveLogPanel } from "@/components/live_log_panel";

export default function EnvironmentDetailPage() {
  const params = useParams<{ id: string }>();
  const envId = params.id;

  const [env, setEnv] = useState<GhostShipEnvironment | null>(null);
  const [deployments, setDeployments] = useState<GhostShipDeployment[]>([]);
  const [revisions, setRevisions] = useState<GhostShipRevision[]>([]);
  const [variables, setVariables] = useState<EnvironmentVariableRow[]>([]);
  const [metrics, setMetrics] = useState<EnvironmentMetricsSummary | null>(null);
  const [selectedDeploymentId, setSelectedDeploymentId] = useState<string | null>(null);

  const [imageRef, setImageRef] = useState("");
  const [varKey, setVarKey] = useState("");
  const [varValue, setVarValue] = useState("");
  const [varKind, setVarKind] = useState<"config" | "secret">("config");
  const [scalingMode, setScalingMode] = useState<"fixed" | "hibernate" | "hpa">("fixed");
  const [cpuReq, setCpuReq] = useState("100");
  const [cpuLim, setCpuLim] = useState("500");
  const [memReq, setMemReq] = useState("64");
  const [memLim, setMemLim] = useState("256");
  const [replicasInput, setReplicasInput] = useState("1");
  const [hpaMin, setHpaMin] = useState("1");
  const [hpaMax, setHpaMax] = useState("4");
  const [hpaTarget, setHpaTarget] = useState("60");
  const [idleThreshold, setIdleThreshold] = useState("1800");
  const [autoRepair, setAutoRepair] = useState(false);
  const [policyInitialized, setPolicyInitialized] = useState(false);
  const [builds, setBuilds] = useState<Array<{ id: string; workflow_run_id: number; commit_sha: string; status: string; pr_number: number | null; run_url: string | null }>>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [envData, depData, revData, varData, metricsData] = await Promise.all([
        requestGhostShipApi<GhostShipEnvironment>(`/api/v1/environments/${envId}`),
        requestGhostShipApi<GhostShipDeployment[]>(`/api/v1/environments/${envId}/deployments`),
        requestGhostShipApi<GhostShipRevision[]>(`/api/v1/environments/${envId}/revisions`),
        requestGhostShipApi<EnvironmentVariableRow[]>(`/api/v1/environments/${envId}/variables`),
        requestGhostShipApi<EnvironmentMetricsSummary>(`/api/v1/environments/${envId}/metrics`),
      ]);
      setEnv(envData);
      if (!policyInitialized) {
        setScalingMode(envData.scaling_mode);
        setCpuReq(String(envData.cpu_request_millicores));
        setCpuLim(String(envData.cpu_limit_millicores));
        setMemReq(String(envData.memory_request_mib));
        setMemLim(String(envData.memory_limit_mib));
        setReplicasInput(String(envData.desired_replicas));
        setHpaMin(String(envData.hpa_min_replicas));
        setHpaMax(String(envData.hpa_max_replicas));
        setHpaTarget(String(envData.hpa_target_cpu_percent));
        setIdleThreshold(String(envData.idle_threshold_seconds));
        setAutoRepair(envData.auto_repair_drift);
        setPolicyInitialized(true);
      }
      const buildRows = await requestGhostShipApi<Array<{ id: string; workflow_run_id: number; commit_sha: string; status: string; pr_number: number | null; run_url: string | null }>>(
        `/api/v1/projects/${envData.project_id}/builds`,
      );
      setBuilds(buildRows);
      setDeployments(depData);
      setRevisions(revData);
      setVariables(varData);
      setMetrics(metricsData);
      if (!selectedDeploymentId && depData.length > 0) {
        setSelectedDeploymentId(depData[0].id);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load environment");
    }
  }, [envId, selectedDeploymentId]);

  useEffect(() => {
    void refreshAll();
    const timer = setInterval(() => void refreshAll(), 5000);
    return () => clearInterval(timer);
  }, [refreshAll]);

  async function handleDeploy(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      const res = await requestGhostShipApi<{ deployment_id: string }>(
        `/api/v1/environments/${envId}/deploy`,
        { method: "POST", body: JSON.stringify({ image_ref: imageRef }) },
      );
      setSelectedDeploymentId(res.deployment_id);
      setMessage(`Deployment queued (${res.deployment_id})`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Deploy failed");
    }
  }

  async function triggerLifecycleAction(action: "restart" | "stop" | "start" | "delete") {
    setError(null);
    try {
      const method = action === "delete" ? "DELETE" : "POST";
      await requestGhostShipApi(`/api/v1/environments/${envId}/${action === "delete" ? "" : action}`, {
        method,
      });
      setMessage(`${action.toUpperCase()} requested`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : `${action} failed`);
    }
  }

  async function handleRollback(revisionId: string) {
    setError(null);
    try {
      const res = await requestGhostShipApi<{ deployment_id: string }>(
        `/api/v1/environments/${envId}/rollback`,
        { method: "POST", body: JSON.stringify({ revision_id: revisionId }) },
      );
      setSelectedDeploymentId(res.deployment_id);
      setMessage(`Manual rollback queued to revision ${revisionId.slice(0, 8)}`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rollback failed");
    }
  }

  async function handleSaveVariable(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await requestGhostShipApi(`/api/v1/environments/${envId}/variables`, {
        method: "POST",
        body: JSON.stringify({ key: varKey, value: varValue, kind: varKind }),
      });
      setVarKey("");
      setVarValue("");
      setMessage("Variable saved (redeploy to apply to Pods).");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save variable failed");
    }
  }

  async function handleSaveScalingMode() {
    setError(null);
    try {
      await requestGhostShipApi(`/api/v1/environments/${envId}/resources`, {
        method: "PATCH",
        body: JSON.stringify({
          scaling_mode: scalingMode,
          cpu_request_millicores: Number(cpuReq),
          cpu_limit_millicores: Number(cpuLim),
          memory_request_mib: Number(memReq),
          memory_limit_mib: Number(memLim),
          desired_replicas: Number(replicasInput),
          hpa_min_replicas: Number(hpaMin),
          hpa_max_replicas: Number(hpaMax),
          hpa_target_cpu_percent: Number(hpaTarget),
          idle_threshold_seconds: Number(idleThreshold),
          auto_repair_drift: autoRepair,
        }),
      });
      setMessage(`Resources & policy saved (mode='${scalingMode}'). Redeploy to apply pod resource changes.`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update resources & scaling mode");
    }
  }

  if (!env) {
    return <p className="text-sm text-slate-400">Loading environment…</p>;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <a href="/" className="text-xs text-cyan-400 hover:underline">
            ← All projects
          </a>
          <div className="mt-1 flex items-center gap-3">
            <h1 className="text-2xl font-semibold text-white">
              {env.hostname}
            </h1>
            <StatusBadge status={env.observed_status} stale={env.observation_stale} />
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Namespace: <code>{env.namespace}</code> · URL:{" "}
            <a href={env.url} target="_blank" rel="noreferrer" className="text-cyan-300 hover:underline">
              {env.url}
            </a>{" "}
            · Generation: {env.observed_generation}/{env.desired_generation} · Mode:{" "}
            <code>{env.scaling_mode}</code>
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button onClick={() => void triggerLifecycleAction("restart")} className="rounded border border-slate-700 px-3 py-1.5 text-xs hover:bg-slate-900">Restart</button>
          <button onClick={() => void triggerLifecycleAction("stop")} className="rounded border border-amber-700 px-3 py-1.5 text-xs text-amber-200 hover:bg-amber-950/60">Stop</button>
          <button onClick={() => void triggerLifecycleAction("start")} className="rounded border border-emerald-700 px-3 py-1.5 text-xs text-emerald-200 hover:bg-emerald-950/60">Start</button>
          <button onClick={() => void triggerLifecycleAction("delete")} className="rounded border border-rose-700 px-3 py-1.5 text-xs text-rose-200 hover:bg-rose-950/60">Delete</button>
        </div>
      </div>

      {message && <div className="rounded border border-emerald-700/60 bg-emerald-950/50 p-3 text-xs text-emerald-200">{message}</div>}
      {error && <div className="rounded border border-rose-700/60 bg-rose-950/50 p-3 text-xs text-rose-200">{error}</div>}

      <div className="grid gap-3 md:grid-cols-5">
        <MetricCard label="CPU" value={metrics?.cpu_millicores != null ? `${metrics.cpu_millicores}m` : "Unavailable"} />
        <MetricCard label="RAM" value={metrics?.memory_mib != null ? `${metrics.memory_mib} MiB` : "Unavailable"} />
        <MetricCard label="RPS" value={metrics?.requests_per_second != null ? `${metrics.requests_per_second}` : "Unavailable"} />
        <MetricCard label="5xx Ratio" value={metrics?.http_5xx_ratio != null ? `${(metrics.http_5xx_ratio * 100).toFixed(2)}%` : "Unavailable"} />
        <MetricCard label="Restarts" value={metrics?.pod_restarts != null ? `${metrics.pod_restarts}` : "Unavailable"} />
      </div>

      {env.drift_summary.length > 0 && (
        <section className="rounded-lg border border-amber-700/60 bg-amber-950/30 p-4 text-xs text-amber-200">
          <h2 className="mb-1 font-semibold">Drift Detected ({env.drift_summary.length} owned field(s))</h2>
          <ul className="list-disc pl-5 space-y-0.5">
            {env.drift_summary.map((d, i) => (
              <li key={i}>
                <code>{d.field}</code>: desired=<code>{String(d.desired)}</code>, actual=<code>{String(d.actual)}</code>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-lg border border-slate-800 bg-slate-950 p-4">
          <h2 className="mb-2 text-sm font-semibold text-white">Deploy Immutable Image Digest</h2>
          <form onSubmit={handleDeploy} className="flex gap-2">
            <input
              value={imageRef}
              onChange={(e) => setImageRef(e.target.value)}
              placeholder="ghcr.io/org/app@sha256:..."
              className="flex-1 rounded border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-mono"
              required
            />
            <button type="submit" className="rounded bg-cyan-500 px-4 py-2 text-xs font-medium text-slate-950 hover:bg-cyan-400">
              Deploy
            </button>
          </form>
        </section>

        <section className="rounded-lg border border-slate-800 bg-slate-950 p-4 space-y-2">
          <h2 className="text-sm font-semibold text-white">Resources, Drift & Scaling Policy</h2>
          <div className="flex items-center gap-2">
            <select
              value={scalingMode}
              onChange={(e) => setScalingMode(e.target.value as "fixed" | "hibernate" | "hpa")}
              className="flex-1 rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs"
            >
              <option value="fixed">Fixed Replicas</option>
              <option value="hibernate">Ghost Mode (Scale-to-Zero + Single-Flight Wake)</option>
              <option value="hpa">CPU HPA (mutually exclusive with Ghost Mode)</option>
            </select>
            <button onClick={() => void handleSaveScalingMode()} className="rounded border border-cyan-600 px-4 py-1.5 text-xs text-cyan-200 hover:bg-cyan-950/60">
              Save Policy
            </button>
          </div>
          <div className="grid grid-cols-3 gap-2 text-[11px]">
            <label className="text-slate-400">CPU req (m)<input type="number" value={cpuReq} onChange={(e) => setCpuReq(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">CPU lim (m)<input type="number" value={cpuLim} onChange={(e) => setCpuLim(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">Replicas<input type="number" value={replicasInput} onChange={(e) => setReplicasInput(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">RAM req (Mi)<input type="number" value={memReq} onChange={(e) => setMemReq(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">RAM lim (Mi)<input type="number" value={memLim} onChange={(e) => setMemLim(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">Idle sec<input type="number" value={idleThreshold} onChange={(e) => setIdleThreshold(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">HPA min<input type="number" value={hpaMin} onChange={(e) => setHpaMin(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">HPA max<input type="number" value={hpaMax} onChange={(e) => setHpaMax(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
            <label className="text-slate-400">HPA CPU %<input type="number" value={hpaTarget} onChange={(e) => setHpaTarget(e.target.value)} className="mt-0.5 w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-white" /></label>
          </div>
          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input type="checkbox" checked={autoRepair} onChange={(e) => setAutoRepair(e.target.checked)} />
            Auto-repair owned-field drift via reconciler queue
          </label>
        </section>
      </div>

      <LiveLogPanel environmentId={envId} selectedDeploymentId={selectedDeploymentId} />

      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-lg border border-slate-800 bg-slate-950 p-4">
          <h2 className="mb-2 text-sm font-semibold text-white">Deployment History</h2>
          <div className="space-y-2 text-xs">
            {deployments.map((dep) => (
              <div
                key={dep.id}
                onClick={() => setSelectedDeploymentId(dep.id)}
                className={`cursor-pointer rounded border p-2.5 ${
                  selectedDeploymentId === dep.id
                    ? "border-cyan-600 bg-slate-900"
                    : "border-slate-800 hover:bg-slate-900/50"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-slate-300">gen {dep.generation} · {dep.cause}</span>
                  <StatusBadge status={dep.status} />
                </div>
                {dep.error_reason && (
                  <p className="mt-1 text-rose-300">{dep.error_reason}</p>
                )}
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-lg border border-slate-800 bg-slate-950 p-4">
          <h2 className="mb-2 text-sm font-semibold text-white">Retained Revisions (Rollback)</h2>
          <div className="space-y-2 text-xs">
            {revisions.map((rev) => (
              <div key={rev.id} className="flex items-center justify-between gap-2 rounded border border-slate-800 p-2.5">
                <div className="truncate font-mono text-[11px] text-slate-300">
                  {rev.image_ref.slice(0, 48)}…
                  {rev.known_good && (
                    <span className="ml-2 rounded bg-emerald-950 px-1.5 py-0.5 text-emerald-300">known-good</span>
                  )}
                </div>
                <button
                  onClick={() => void handleRollback(rev.id)}
                  className="shrink-0 rounded border border-slate-700 px-2.5 py-1 hover:bg-slate-800"
                >
                  Rollback
                </button>
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="rounded-lg border border-slate-800 bg-slate-950 p-4">
        <h2 className="mb-2 text-sm font-semibold text-white">CI Builds (GitHub Actions)</h2>
        {builds.length === 0 ? (
          <p className="text-xs text-slate-500">No CI builds recorded yet for this project.</p>
        ) : (
          <div className="space-y-1.5 text-xs">
            {builds.map((b) => (
              <div key={b.id} className="flex items-center justify-between rounded border border-slate-800 px-3 py-1.5 font-mono">
                <span>
                  run #{b.workflow_run_id} · {b.commit_sha.slice(0, 10)}
                  {b.pr_number != null ? ` · PR #${b.pr_number}` : ""}
                </span>
                <div className="flex items-center gap-2">
                  <StatusBadge status={b.status} />
                  {b.run_url && (
                    <a href={b.run_url} target="_blank" rel="noreferrer" className="text-cyan-400 hover:underline">
                      Logs →
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="rounded-lg border border-slate-800 bg-slate-950 p-4">
        <h2 className="mb-2 text-sm font-semibold text-white">Environment Variables & Encrypted Secrets</h2>
        <form onSubmit={handleSaveVariable} className="mb-3 grid gap-2 md:grid-cols-4">
          <input value={varKey} onChange={(e) => setVarKey(e.target.value)} placeholder="KEY_NAME" className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-mono" required />
          <input value={varValue} onChange={(e) => setVarValue(e.target.value)} placeholder="Value" className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs" required />
          <select value={varKind} onChange={(e) => setVarKind(e.target.value as "config" | "secret")} className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs">
            <option value="config">ConfigMap (plain)</option>
            <option value="secret">Secret (encrypted in DB)</option>
          </select>
          <button type="submit" className="rounded bg-cyan-500 px-4 py-1.5 text-xs font-medium text-slate-950 hover:bg-cyan-400">
            Save Variable
          </button>
        </form>
        <div className="space-y-1 text-xs">
          {variables.map((v) => (
            <div key={`${v.key}-${v.version}`} className="flex justify-between rounded border border-slate-800 px-3 py-1.5 font-mono">
              <span>{v.key} <span className="text-slate-500">({v.kind} v{v.version})</span></span>
              <span className="text-slate-400">{v.value}</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function MetricCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
      <div className="text-[11px] uppercase tracking-wider text-slate-400">{label}</div>
      <div className="mt-1 text-sm font-semibold text-white">{value}</div>
    </div>
  );
}

