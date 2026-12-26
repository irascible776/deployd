"use client";

import { ProjectSettings } from "@/components/project_settings";
import { EnvImport } from "@/components/env_import";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import {
  EnvironmentMemoryHistory,
  EnvironmentMetricsSummary,
  EnvironmentVariableRow,
  GRAFANA_URL,
  GhostShipDeployment,
  GhostShipEnvironment,
  GhostShipProject,
  GhostShipRevision,
  formatRelativeTimestamp,
  isEnvironmentPaused,
  requestGhostShipApi,
} from "@/lib/ghostship_api";
import { StatusBadge } from "@/components/status_badge";
import { LiveLogPanel } from "@/components/live_log_panel";
import { MemoryAreaChart } from "@/components/memory_area_chart";
import { ConfirmRemoveModal } from "@/components/confirm_remove_modal";
import { NetworkLinks } from "@/components/network_links";
import { EnvironmentState } from "@/components/environment_state";

type DetailTab = "overview" | "logs" | "env" | "network" | "settings" | "deploys";

interface BuildRow {
  id: string;
  workflow_run_id: number;
  commit_sha: string;
  status: string;
  pr_number: number | null;
  run_url: string | null;
}

export default function EnvironmentDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const envId = params.id;

  const [activeTab, setActiveTab] = useState<DetailTab>("overview");
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("tab") === "deploys") setActiveTab("deploys");
  }, [envId]);
  const [project, setProject] = useState<GhostShipProject | null>(null);
  const [projectEnvs, setProjectEnvs] = useState<GhostShipEnvironment[]>([]);
  const [env, setEnv] = useState<GhostShipEnvironment | null>(null);
  const [deployments, setDeployments] = useState<GhostShipDeployment[]>([]);
  const [revisions, setRevisions] = useState<GhostShipRevision[]>([]);
  const [variables, setVariables] = useState<EnvironmentVariableRow[]>([]);
  const [metrics, setMetrics] = useState<EnvironmentMetricsSummary | null>(null);
  const [memoryHistory, setMemoryHistory] = useState<EnvironmentMemoryHistory | null>(null);
  const [builds, setBuilds] = useState<BuildRow[]>([]);
  const [selectedDeploymentId, setSelectedDeploymentId] = useState<string | null>(null);

  const [imageRef, setImageRef] = useState("");
  const [search, setSearch] = useState("");
  const [varKey, setVarKey] = useState("");
  const [varValue, setVarValue] = useState("");
  const [varKind, setVarKind] = useState<"config" | "secret">("secret");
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

  const policyInitializedRef = useRef<string | null>(null);
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [confirmRemoveOpen, setConfirmRemoveOpen] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [envData, depData, revData, varData, metricsData, historyData] =
        await Promise.all([
          requestGhostShipApi<GhostShipEnvironment>(`/api/v1/environments/${envId}`),
          requestGhostShipApi<GhostShipDeployment[]>(`/api/v1/environments/${envId}/deployments`),
          requestGhostShipApi<GhostShipRevision[]>(`/api/v1/environments/${envId}/revisions`),
          requestGhostShipApi<EnvironmentVariableRow[]>(`/api/v1/environments/${envId}/variables`),
          requestGhostShipApi<EnvironmentMetricsSummary>(`/api/v1/environments/${envId}/metrics`).catch(
            () => null,
          ),
          requestGhostShipApi<EnvironmentMemoryHistory>(
            `/api/v1/environments/${envId}/metrics/history`,
          ).catch(() => null),
        ]);

      setEnv(envData);
      if (policyInitializedRef.current !== envData.id) {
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
        policyInitializedRef.current = envData.id;
      }

      const [projectData, envsData, buildRows] = await Promise.all([
        requestGhostShipApi<GhostShipProject>(`/api/v1/projects/${envData.project_id}`),
        requestGhostShipApi<GhostShipEnvironment[]>(
          `/api/v1/projects/${envData.project_id}/environments`,
        ),
        requestGhostShipApi<BuildRow[]>(`/api/v1/projects/${envData.project_id}/builds`),
      ]);

      setProject(projectData);
      setProjectEnvs(envsData);
      setBuilds(buildRows);
      setDeployments(depData);
      setRevisions(revData);
      setVariables(varData);
      setMetrics(metricsData);
      setMemoryHistory(historyData);
      setSelectedDeploymentId((current) =>
        current || (depData.length > 0 ? depData[0].id : null),
      );
      setError(null);
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 401) {
        router.push("/");
        return;
      }
      setError(err instanceof Error ? err.message : "Could not load project");
    }
  }, [envId, router]);

  useEffect(() => {
    void refreshAll();
    const timer = setInterval(() => void refreshAll(), 6000);
    return () => clearInterval(timer);
  }, [refreshAll]);

  async function handleCopyUrl() {
    if (!env) return;
    try {
      await navigator.clipboard.writeText(env.url);
      setCopiedUrl(true);
      setTimeout(() => setCopiedUrl(false), 1800);
    } catch {
      setMessage("Copy unavailable — select the URL manually.");
    }
  }

  async function handleLifecycleAction(action: "restart" | "stop" | "start") {
    setBusyAction(action);
    setError(null);
    try {
      await requestGhostShipApi(`/api/v1/environments/${envId}/${action}`, {
        method: "POST",
      });
      const label =
        action === "stop" ? "Pause" : action === "start" ? "Resume" : "Restart";
      setMessage(`${label} requested.`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : `${action} failed`);
    } finally {
      setBusyAction(null);
    }
  }

  async function handleConfirmRemove() {
    if (!env) return;
    setBusyAction("remove");
    setError(null);
    try {
      await requestGhostShipApi(`/api/v1/projects/${env.project_id}`, {
        method: "DELETE",
      });
      setConfirmRemoveOpen(false);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove project");
      setBusyAction(null);
    }
  }

  async function handleDeploy(event: FormEvent) {
    event.preventDefault();
    setBusyAction("deploy");
    setError(null);
    try {
      const res = await requestGhostShipApi<{ deployment_id: string }>(
        `/api/v1/environments/${envId}/deploy`,
        { method: "POST", body: JSON.stringify({ image_ref: imageRef.trim() }) },
      );
      setSelectedDeploymentId(res.deployment_id);
      setImageRef("");
      setMessage("Deploy queued.");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Deploy failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRollback(revisionId: string) {
    if (!window.confirm("Roll back to the selected release and its saved configuration?")) return;
    setError(null);
    try {
      const res = await requestGhostShipApi<{ deployment_id: string }>(
        `/api/v1/environments/${envId}/rollback`,
        { method: "POST", body: JSON.stringify({ revision_id: revisionId }) },
      );
      setSelectedDeploymentId(res.deployment_id);
      setMessage("Rollback queued.");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rollback failed");
    }
  }

  async function handleSaveVariable(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!varValue && !window.confirm("Save an empty value for " + varKey + "?")) return;
    try {
      await requestGhostShipApi(`/api/v1/environments/${envId}/variables`, {
        method: "POST",
        body: JSON.stringify({
          key: varKey.trim(),
          value: varValue,
          kind: varKind,
        }),
      });
      setVarKey("");
      setVarValue("");
      setMessage("Variable saved. Redeploy to apply changes.");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save variable");
    }
  }

  async function handleSaveScalingPolicy() {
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
      setMessage("Settings saved. Redeploy to apply pod resource changes.");
      await refreshAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save settings");
    }
  }

  if (!env && error) {
    return (
      <section role="alert" className="bento-tile tile-glass space-y-4 p-6">
        <p>Could not load this project. ({error})</p>
        <button className="pill-primary" onClick={() => void refreshAll()}>Retry</button>
      </section>
    );
  }

  if (!env) {
    return <p className="text-sm text-muted">Loading project…</p>;
  }

  const paused = isEnvironmentPaused(env.desired_state, env.observed_status);
  const displayName = project?.slug || env.hostname;
  const cpuText = metrics?.cpu_millicores != null ? `${metrics.cpu_millicores}m` : "Unavailable";
  const memText = metrics?.memory_mib != null ? `${metrics.memory_mib} MiB` : "Unavailable";
  const rpsText =
    metrics?.requests_per_second != null ? `${metrics.requests_per_second}/s` : "Unavailable";
  const err5xxText =
    metrics?.http_5xx_ratio != null
      ? `${(metrics.http_5xx_ratio * 100).toFixed(2)}%`
      : "Unavailable";
  const restartsText = metrics?.pod_restarts != null ? `${metrics.pod_restarts}` : "Unavailable";

  return (
    <div className="space-y-5">
      {/* Header Bento tile */}
      <section className="bento-tile tile-lagoon space-y-5 p-6 sm:p-7">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-2">
            <a
              href="/"
              className="inline-block text-xs text-muted hover:text-[#dce9eb]"
            >
              ← Back to dashboard
            </a>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="text-2xl font-semibold tracking-tight text-[#ebf5f7]">
                {displayName}
              </h1>
              <StatusBadge
                status={env.observed_status}
                stale={env.observation_stale}
              />
              {projectEnvs.length > 1 && (
                <select
                  value={env.id}
                  onChange={(event) => router.push(`/environments/${event.target.value}`)}
                  className="bento-input rounded-full py-1 text-xs"
                  style={{ width: "auto" }}
                >
                  {projectEnvs.map((candidate) => (
                    <option key={candidate.id} value={candidate.id}>
                      {candidate.kind === "preview"
                        ? `PR #${candidate.pr_number} preview`
                        : `Production (${candidate.external_key})`}
                    </option>
                  ))}
                </select>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <a
                href={env.url}
                target="_blank"
                rel="noopener noreferrer"
                className="font-mono text-link-soft hover:underline"
              >
                {env.url} ↗
              </a>
              <button
                type="button"
                onClick={() => void handleCopyUrl()}
                className="pill-btn px-2.5 py-1"
              >
                {copiedUrl ? "Copied" : "Copy"}
              </button>
              <span className="text-subtle">
                · {formatRelativeTimestamp(env.last_observed_at)}
              </span>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => void handleLifecycleAction(paused ? "start" : "stop")}
              className="pill-btn"
            >
              {paused ? "Resume" : "Pause"}
            </button>
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => void handleLifecycleAction("restart")}
              className="pill-btn"
            >
              Restart
            </button>
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => setConfirmRemoveOpen(true)}
              className="pill-danger"
            >
              Remove
            </button>
          </div>
        </div>

        {env.drift_summary.length > 0 && (
          <div
            className="rounded-2xl px-4 py-3 text-xs"
            style={{ background: "rgba(232, 190, 140, 0.14)", color: "#edd0ad" }}
          >
            Settings changed outside deployd ({env.drift_summary.length} field
            {env.drift_summary.length > 1 ? "s" : ""}). Redeploy or enable auto-repair under Settings.
          </div>
        )}

        <div className="bento-inset inline-flex max-w-full gap-1 overflow-x-auto whitespace-nowrap rounded-full p-1">
          {(
            [
              ["overview", "Overview"],
              ["logs", "Logs"],
              ["env", "Environment"],
              ["network", "Networking"],
              ["deploys", "Deployments"],
              ["settings", "Settings"],
            ] as Array<[DetailTab, string]>
          ).map(([tabId, label]) => (
            <button
              key={tabId}
              type="button"
              onClick={() => setActiveTab(tabId)}
              className={`bento-tab ${activeTab === tabId ? "bento-tab-active" : ""}`}
            >
              {label}
            </button>
          ))}
        </div>
      </section>

      {message && (
        <div
          className="rounded-2xl px-4 py-3 text-xs"
          style={{ background: "rgba(130, 210, 190, 0.15)", color: "#a7e3d4" }}
        >
          {message}
        </div>
      )}
      {error && (
        <div
          className="rounded-2xl px-4 py-3 text-xs"
          style={{ background: "rgba(232, 135, 140, 0.18)", color: "#f0b6b8" }}
        >
          {error}
        </div>
      )}

      {/* Tab: Overview */}
      {activeTab === "overview" && (
        <div className="grid gap-5 md:grid-cols-3">
          <EnvironmentState environment={env} />
          <section className="bento-tile tile-lavender space-y-4 p-6 md:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div>
                <h2 className="text-sm font-medium text-[#ebf5f7]">
                  Memory · 30 min
                </h2>
                <p className="mt-0.5 text-subtle">
                  {memoryHistory?.status === "ok"
                    ? "Live data from Prometheus"
                    : "Waiting for Prometheus memory history"}
                </p>
              </div>
              <a
                href={GRAFANA_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="pill-btn"
              >
                Grafana ↗
              </a>
            </div>
            <MemoryAreaChart
              points={memoryHistory?.points || []}
              memoryLimitMib={env.memory_limit_mib}
            />
          </section>

          <section className="bento-tile tile-apricot flex flex-col justify-between gap-5 p-6">
            <div className="space-y-2.5 text-xs">
              <div className="text-muted">Live usage</div>
              <div className="font-mono text-xl font-semibold text-[#f3eae6]">
                {cpuText === "Unavailable" && memText === "Unavailable"
                  ? "Unavailable"
                  : `${cpuText} · ${memText}`}
              </div>
              <div className="bento-inset space-y-1.5 p-3.5 text-xs">
                <div className="flex justify-between">
                  <span className="text-muted">Restarts</span>
                  <span className="font-mono">{restartsText}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted">Requests</span>
                  <span className="font-mono">{rpsText}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted">5xx errors</span>
                  <span className="font-mono">{err5xxText}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted">Port</span>
                  <span className="font-mono">{project?.default_port ?? 8000}</span>
                </div>
              </div>
            </div>

            <form onSubmit={handleDeploy} className="space-y-2">
              <p className="break-words text-xs text-muted">
                Paste the full image reference from your build, including @sha256.
                Allowed source: {project?.allowed_image_prefix}
              </p>
              <input
                aria-label="Image digest"
                value={imageRef}
                onChange={(event) => setImageRef(event.target.value)}
                placeholder="image@sha256:..."
                className="bento-input font-mono text-xs"
                required
              />
              <button
                type="submit"
                disabled={busyAction !== null}
                className="pill-primary w-full"
              >
                {busyAction === "deploy" ? "Queueing…" : "Deploy"}
              </button>
            </form>
          </section>
        </div>
      )}

      {/* Tab: Logs */}
      {activeTab === "logs" && (
        <LiveLogPanel
          environmentId={envId}
          builds={builds}
          deployments={deployments}
          selectedDeploymentId={selectedDeploymentId}
          onSelectDeployment={setSelectedDeploymentId}
        />
      )}

      {activeTab === "settings" && project && (
        <div className="space-y-5">
          <ProjectSettings key={project.id} project={project} onSaved={() => void refreshAll()} />
          <section className="bento-tile tile-glass space-y-4 p-6 text-xs">
            <h2 className="text-sm font-medium text-[#ebf5f7]">
              Scaling &amp; resources
            </h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1.5">
                <span className="pl-1 text-muted">Mode</span>
                <select
                  value={scalingMode}
                  onChange={(event) =>
                    setScalingMode(event.target.value as "fixed" | "hibernate" | "hpa")
                  }
                  className="bento-input"
                >
                  <option value="fixed">Fixed replicas</option>
                  <option value="hibernate">Sleep when idle (Ghost Mode)</option>
                  <option value="hpa">Auto-scale by CPU (HPA)</option>
                </select>
              </label>
              <label className="space-y-1.5">
                <span className="pl-1 text-muted">Replicas</span>
                <input
                  type="number"
                  value={replicasInput}
                  onChange={(event) => setReplicasInput(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <label className="space-y-1">
                <span className="pl-1 text-muted">CPU req (m)</span>
                <input
                  type="number"
                  value={cpuReq}
                  onChange={(event) => setCpuReq(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="pl-1 text-muted">CPU lim (m)</span>
                <input
                  type="number"
                  value={cpuLim}
                  onChange={(event) => setCpuLim(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="pl-1 text-muted">RAM req (Mi)</span>
                <input
                  type="number"
                  value={memReq}
                  onChange={(event) => setMemReq(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="pl-1 text-muted">RAM lim (Mi)</span>
                <input
                  type="number"
                  value={memLim}
                  onChange={(event) => setMemLim(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
            </div>

            {scalingMode === "hpa" && (
              <div className="grid grid-cols-3 gap-3">
                <label className="space-y-1">
                  <span className="pl-1 text-muted">Min replicas</span>
                  <input
                    type="number"
                    value={hpaMin}
                    onChange={(event) => setHpaMin(event.target.value)}
                    className="bento-input font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="pl-1 text-muted">Max replicas</span>
                  <input
                    type="number"
                    value={hpaMax}
                    onChange={(event) => setHpaMax(event.target.value)}
                    className="bento-input font-mono"
                  />
                </label>
                <label className="space-y-1">
                  <span className="pl-1 text-muted">Target CPU %</span>
                  <input
                    type="number"
                    value={hpaTarget}
                    onChange={(event) => setHpaTarget(event.target.value)}
                    className="bento-input font-mono"
                  />
                </label>
              </div>
            )}

            {scalingMode === "hibernate" && (
              <label className="block max-w-xs space-y-1">
                <span className="pl-1 text-muted">Idle seconds before sleep</span>
                <input
                  type="number"
                  value={idleThreshold}
                  onChange={(event) => setIdleThreshold(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
            )}

            <label className="flex cursor-pointer items-center gap-2 pl-1 text-muted">
              <input
                type="checkbox"
                checked={autoRepair}
                onChange={(event) => setAutoRepair(event.target.checked)}
              />
              Auto-repair drift if edited outside deployd
            </label>

            <button
              type="button"
              onClick={() => void handleSaveScalingPolicy()}
              className="pill-primary"
            >
              Save resources
            </button>
          </section>

        </div>
      )}
      {activeTab === "network" && (
        <NetworkLinks key={env.id} environment={env} onSaved={() => void refreshAll()} />
      )}

      {activeTab === "env" && (
        <section className="bento-tile tile-glass space-y-5 p-6">
          {!!env.pending_variables?.length && <p className="break-all text-sm text-amber-200">
            Pending redeploy · {env.pending_variables.join(", ")}
          </p>}
          {env.kind === "production" && (
            <EnvImport key={envId} environmentId={envId} project={displayName}
              onSaved={(count) => {
                setVarKey("");
                setVarValue("");
                setMessage(`Imported ${count} secret values. Redeploy to apply changes.`);
                void refreshAll();
              }} />
          )}
          <form
            onSubmit={handleSaveVariable}
            className="grid items-end gap-3 sm:grid-cols-12"
          >
            <div className="space-y-1 sm:col-span-4">
              <label className="block pl-1 text-xs text-muted">Key</label>
              <input
                value={varKey}
                onChange={(event) => setVarKey(event.target.value)}
                placeholder="LOG_LEVEL"
                className="bento-input font-mono"
                required
              />
            </div>
            <div className="space-y-1 sm:col-span-4">
              <label className="block pl-1 text-xs text-muted">Value</label>
              <input
                type={varKind === "secret" ? "password" : "text"}
                autoComplete="off"
                value={varValue}
                onChange={(event) => setVarValue(event.target.value)}
                placeholder="info"
                className="bento-input"
              />
            </div>
            <div className="space-y-1 sm:col-span-2">
              <label className="block pl-1 text-xs text-muted">Type</label>
              <select
                value={varKind}
                onChange={(event) =>
                  setVarKind(event.target.value as "config" | "secret")
                }
                className="bento-input"
              >
                <option value="config">Plain</option>
                <option value="secret">Secret</option>
              </select>
            </div>
            <div className="sm:col-span-2">
              <button type="submit" className="pill-primary w-full">
                Save
              </button>
            </div>
          </form>

          <input className="bento-input" type="search" aria-label="Search keys" placeholder="Search keys"
            value={search} onChange={e => setSearch(e.target.value)} />
          <div className="space-y-2">
            {variables.length === 0 ? (
              <p className="pl-1 text-xs text-subtle">No variables saved yet.</p>
            ) : (
              variables.filter(v => v.key.toLowerCase().includes(search.toLowerCase())).map((variable) => (
                <div
                  key={`${variable.key}-${variable.version}`}
                  className="bento-inset flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs"
                >
                  <div className="flex min-w-0 flex-wrap items-center gap-3 font-mono">
                    <span className="text-[#ebf5f7]">{variable.key}</span>
                    <span className="truncate text-muted">{variable.value}</span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-subtle">
                      {variable.kind === "secret" ? "Secret" : "Plain"} · v{variable.version}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setVarKey(variable.key);
                        setVarKind(variable.kind);
                        setVarValue(
                          variable.kind === "secret" ? "" : variable.value || "",
                        );
                      }}
                      className="pill-btn px-3 py-1"
                    >
                      Edit
                    </button>
                    <button type="button" className="pill-btn px-3 py-1" onClick={async () => {
                      if (!window.confirm("Delete " + variable.key + " from the next deployment?")) return;
                      try {
                        await requestGhostShipApi("/api/v1/environments/" + envId + "/variables/" + variable.key + "?version=" + variable.version, { method: "DELETE" });
                        setMessage("Variable deleted. Redeploy to apply changes.");
                        setVarKey("");
                        setVarValue("");
                        await refreshAll();
                      } catch (err) {
                        setError(err instanceof Error ? err.message : "Delete failed");
                      }
                    }}>Delete</button>
                  </div>
                </div>
              ))
            )}
          </div>

          <p className="pl-1 text-xs text-subtle">
            Click Edit to replace any variable&apos;s value. Secrets are encrypted in PostgreSQL and hidden here. Redeploy to apply changes.
          </p>
        </section>
      )}

      {/* Tab: Deployments */}
      {activeTab === "deploys" && (
        <div className="space-y-5">
          <section className="bento-tile tile-glass space-y-3 p-6">
            <h2 className="text-sm font-medium text-[#ebf5f7]">
              Retained versions (rollback)
            </h2>
            {revisions.length === 0 ? (
              <p className="text-xs text-subtle">No deployed versions yet.</p>
            ) : (
              revisions.map((revision) => {
                const isCurrent = revision.id === env.active_revision_id;
                return (
                  <div
                    key={revision.id}
                    className="bento-inset flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="truncate font-mono text-[#dce9eb]">
                        {revision.image_ref}
                      </div>
                      <div className="text-subtle">
                        {revision.known_good ? "Verified" : "Unverified"}
                        {revision.created_at && ` · ${new Date(revision.created_at).toLocaleString()}`}
                        {!!revision.changed_fields?.length && (
                          <div>Changed since previous version · {revision.changed_fields.join(", ")}</div>
                        )}
                        {revision.commit_sha ? ` · ${revision.commit_sha.slice(0, 8)}` : ""}
                      </div>
                    </div>
                    {isCurrent ? (
                      <span
                        className="rounded-full px-3 py-1"
                        style={{
                          background: "rgba(130, 210, 190, 0.18)",
                          color: "#a7e3d4",
                        }}
                      >
                        Current
                      </span>
                    ) : (
                      <button
                        type="button"
                        disabled={!revision.known_good}
                        onClick={() => void handleRollback(revision.id)}
                        className="pill-btn"
                      >
                        Roll back
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </section>

          <section className="bento-tile tile-glass space-y-3 p-6">
            <h2 className="text-sm font-medium text-[#ebf5f7]">
              Recent deploys
            </h2>
            {deployments.length === 0 ? (
              <p className="text-xs text-subtle">No deploys yet.</p>
            ) : (
              deployments.map((dep) => (
                <div
                  key={dep.id}
                  onClick={() => {
                    setSelectedDeploymentId(dep.id);
                    setActiveTab("logs");
                  }}
                  className="bento-inset flex cursor-pointer flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs hover:brightness-110"
                >
                  <div className="space-y-0.5">
                    <div className="text-[#dce9eb]">
                      {dep.cause.replaceAll("_", " ")} ·{" "}
                      <span className="font-mono text-muted">Release {dep.generation}</span>
                    </div>
                    {dep.error_reason && (
                      <details onClick={event => event.stopPropagation()} className="break-all text-rose-200">
                        <summary>Failure details</summary>
                        <p>{dep.error_reason}</p>
                        <p>Current readiness check {project?.ready_path} on port {project?.default_port} · rollout limit {project?.rollout_timeout_seconds}s.</p>
                        <p>Check app logs, image permissions and the listening port before retrying.</p>
                      </details>
                    )}
                  </div>
                  <StatusBadge status={dep.status} />
                </div>
              ))
            )}
          </section>

          {builds.length > 0 && (
            <section className="bento-tile tile-glass space-y-3 p-6">
              <h2 className="text-sm font-medium text-[#ebf5f7]">CI builds</h2>
              {builds.map((build) => (
                <div
                  key={build.id}
                  className="bento-inset flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs"
                >
                  <span className="font-mono text-muted">
                    run #{build.workflow_run_id} · {build.commit_sha.slice(0, 10)}
                    {build.pr_number != null ? ` · PR #${build.pr_number}` : ""}
                  </span>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={build.status} />
                    {build.run_url && (
                      <a
                        href={build.run_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-link-soft hover:underline"
                      >
                        Logs ↗
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </section>
          )}

          <details className="bento-tile tile-glass px-6 py-4 text-xs">
            <summary className="cursor-pointer font-medium text-muted">
              Internal info
            </summary>
            <div className="mt-3 space-y-1 font-mono text-subtle">
              <div>namespace: {env.namespace}</div>
              <div>
                generation: {env.observed_generation} / {env.desired_generation}
              </div>
              <div>desired state: {env.desired_state}</div>
              <div>scaling mode: {env.scaling_mode}</div>
            </div>
          </details>
        </div>
      )}

      <ConfirmRemoveModal
        projectName={confirmRemoveOpen ? displayName : null}
        busy={busyAction === "remove"}
        onCancel={() => setConfirmRemoveOpen(false)}
        onConfirm={() => void handleConfirmRemove()}
      />
    </div>
  );
}
