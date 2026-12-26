"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  EnvironmentMemoryHistory,
  EnvironmentMetricsSummary,
  GhostShipEnvironment,
  GhostShipProject,
  GhostShipDeployment,
  formatRelativeTimestamp,
  isEnvironmentPaused,
  requestGhostShipApi,
} from "@/lib/ghostship_api";
import { StatusBadge } from "@/components/status_badge";
import { MemoryAreaChart } from "@/components/memory_area_chart";
import { ConfirmRemoveModal } from "@/components/confirm_remove_modal";
import { NewProjectModal } from "@/components/new_project_modal";

interface ProjectCardItem {
  project: GhostShipProject;
  primaryEnv: GhostShipEnvironment | null;
  envCount: number;
  metrics: EnvironmentMetricsSummary | null;
  memoryHistory: EnvironmentMemoryHistory | null;
}

const TILE_ROTATION = ["tile-lagoon", "tile-apricot", "tile-lavender"] as const;

export default function HomePage() {
  const router = useRouter();
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const [summary, setSummary] = useState<{
    cpu: number; memory: number; recent: (GhostShipDeployment & {project: string})[];
  } | null>(null);
  const [items, setItems] = useState<ProjectCardItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [email, setEmail] = useState("user");
  const [password, setPassword] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);

  const [newModalOpen, setNewModalOpen] = useState(false);
  const [pendingRemove, setPendingRemove] = useState<GhostShipProject | null>(null);
  const [removeBusy, setRemoveBusy] = useState(false);
  const [busyEnvId, setBusyEnvId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const showToast = useCallback((message: string) => {
    setToast(message);
    setTimeout(() => {
      setToast((current) => (current === message ? null : current));
    }, 2400);
  }, []);

  const loadProjects = useCallback(async () => {
    try {
      const [projects, overview] = await Promise.all([
        requestGhostShipApi<GhostShipProject[]>("/api/v1/projects"),
        requestGhostShipApi<NonNullable<typeof summary>>("/api/v1/dashboard").catch(() => null),
      ]);
      setSummary(overview);
      const rawCards = await Promise.all(
        projects.map(async (project): Promise<ProjectCardItem> => {
          const envs = await requestGhostShipApi<GhostShipEnvironment[]>(
            `/api/v1/projects/${project.id}/environments`,
          );
          const primaryEnv =
            envs.find((env) => env.kind === "production") || envs[0] || null;

          if (!primaryEnv) {
            return {
              project,
              primaryEnv: null,
              envCount: envs.length,
              metrics: null,
              memoryHistory: null,
            };
          }

          const metrics = await requestGhostShipApi<EnvironmentMetricsSummary>(
            `/api/v1/environments/${primaryEnv.id}/metrics`,
          ).catch(() => null);

          return {
            project,
            primaryEnv,
            envCount: envs.length,
            metrics,
            memoryHistory: null,
          };
        }),
      );

      const cards = rawCards.filter(({ primaryEnv }) =>
        primaryEnv?.observed_status !== "deleted"
      ).sort((a, b) => {
        const aRunning =
          a.primaryEnv?.observed_status === "running" ||
          a.primaryEnv?.observed_status === "active"
            ? 0
            : 1;
        const bRunning =
          b.primaryEnv?.observed_status === "running" ||
          b.primaryEnv?.observed_status === "active"
            ? 0
            : 1;
        return aRunning - bRunning;
      });

      if (cards.length > 0 && cards[0].primaryEnv) {
        cards[0].memoryHistory = await requestGhostShipApi<EnvironmentMemoryHistory>(
          `/api/v1/environments/${cards[0].primaryEnv.id}/metrics/history`,
        ).catch(() => null);
      }

      setItems(cards);
      setAuthenticated(true);
      setError(null);
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 401) {
        setError(null);
        setAuthenticated(false);
        return;
      }
      setError(err instanceof Error ? err.message : "Could not load projects");
    }
  }, []);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  useEffect(() => {
    if (!authenticated) return;
    const timer = setInterval(() => void loadProjects(), 10000);
    return () => clearInterval(timer);
  }, [authenticated, loadProjects]);

  async function handleLoginSubmit(event: FormEvent) {
    event.preventDefault();
    setLoginBusy(true);
    setError(null);
    try {
      await requestGhostShipApi("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setPassword("");
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setLoginBusy(false);
    }
  }

  async function handleTogglePause(env: GhostShipEnvironment, projectName: string) {
    const paused = isEnvironmentPaused(env.desired_state, env.observed_status);
    const action = paused ? "start" : "stop";
    setBusyEnvId(env.id);
    setError(null);
    try {
      await requestGhostShipApi(`/api/v1/environments/${env.id}/${action}`, {
        method: "POST",
      });
      showToast(paused ? `Resuming ${projectName}…` : `Pausing ${projectName}…`);
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Could not ${paused ? "resume" : "pause"} ${projectName}`);
    } finally {
      setBusyEnvId(null);
    }
  }

  async function handleConfirmRemove() {
    if (!pendingRemove) return;
    setRemoveBusy(true);
    setError(null);
    try {
      await requestGhostShipApi(`/api/v1/projects/${pendingRemove.id}`, {
        method: "DELETE",
      });
      const removedName = pendingRemove.slug;
      setPendingRemove(null);
      showToast(`Removing ${removedName}…`);
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove project");
    } finally {
      setRemoveBusy(false);
    }
  }

  async function handleCopyUrl(url: string, id: string) {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedId(id);
      showToast(`Copied ${url}`);
      setTimeout(() => {
        setCopiedId((current) => (current === id ? null : current));
      }, 1800);
    } catch {
      showToast("Copy unavailable — select the URL manually");
    }
  }

  async function handleSignOut() {
    await requestGhostShipApi("/api/v1/auth/logout", { method: "POST" });
    setAuthenticated(false);
    setItems([]);
  }

  if (authenticated === null && error) {
    return (
      <section role="alert" className="bento-tile tile-glass space-y-4 p-6">
        <p>Could not load projects. Check that the API is running. ({error})</p>
        <button className="pill-primary" onClick={() => { setError(null); void loadProjects(); }}>
          Retry
        </button>
      </section>
    );
  }

  if (authenticated === null) {
    return <p className="text-sm text-muted">Loading…</p>;
  }

  if (!authenticated) {
    return (
      <div className="py-10 sm:py-16">
        <div className="bento-tile tile-lagoon mx-auto w-full max-w-sm space-y-6 p-7 sm:p-8">
          <div className="space-y-1 text-center">
            <h1 className="text-2xl font-semibold tracking-tight text-[#e6f2f4]">
              Sign in
            </h1>
            <p className="text-xs text-muted">
              Manage your running apps and deploys.
            </p>
          </div>

          {error && (
            <div
              className="rounded-2xl px-4 py-2.5 text-xs"
              style={{ background: "rgba(232, 135, 140, 0.18)", color: "#f0b6b8" }}
            >
              {error}
            </div>
          )}

          <form onSubmit={handleLoginSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label className="block pl-1 text-xs text-muted" htmlFor="login-user">
                User ID
              </label>
              <input
                id="login-user"
                type="text"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="User ID"
                autoComplete="username"
                className="bento-input"
                required
              />
            </div>

            <div className="space-y-1.5">
              <label className="block pl-1 text-xs text-muted" htmlFor="login-pass">
                Password
              </label>
              <input
                id="login-pass"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="Password"
                autoComplete="current-password"
                className="bento-input"
                required
              />
            </div>

            <button
              type="submit"
              disabled={loginBusy}
              className="pill-primary w-full py-2.5"
            >
              {loginBusy ? "Signing in…" : "Sign in"}
            </button>
          </form>
        </div>
      </div>
    );
  }

  const runningCount = items.filter(
    (item) =>
      item.primaryEnv &&
      (item.primaryEnv.observed_status === "running" ||
        item.primaryEnv.observed_status === "active"),
  ).length;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 px-1">
        <div className="space-y-0.5">
          <h1 className="text-2xl font-semibold tracking-tight text-[#e6f2f4]">
            Dashboard
          </h1>
          <p className="text-xs text-muted">
            {runningCount} running · {items.length} total
          </p>
        </div>
        <button type="button" className="pill-primary ml-auto" onClick={() => setNewModalOpen(true)}>
          New project
        </button>
        <button type="button" onClick={() => void handleSignOut()} className="pill-btn">
          Sign out
        </button>
      </div>

      {error && (
        <div
          className="rounded-2xl px-4 py-3 text-xs"
          style={{ background: "rgba(232, 135, 140, 0.18)", color: "#f0b6b8" }}
        >
          {error}
        </div>
      )}

      <section className="grid gap-4 sm:grid-cols-3" id="deployments">
        <div className="bento-inset space-y-2 p-5">
          <h2 className="text-sm font-semibold">Available capacity</h2>
          {summary ? <>
            <p className="text-lg">{summary.cpu} CPU millicores</p>
            <p>{summary.memory} MiB memory</p>
            <p className="text-xs text-muted">Configured budget after platform and application reservations.</p>
          </> : <p>Capacity unavailable</p>}
        </div>
        <div className="bento-inset space-y-2 p-5 sm:col-span-2">
          <h2 className="text-sm font-semibold">Recent deployments</h2>
          {!summary ? <p>History unavailable</p> : !summary.recent.length ? <p>No releases yet.</p> :
            summary.recent.map(dep => <a key={dep.id} href={`/environments/${dep.environment_id}?tab=deploys`}
              className="flex flex-wrap justify-between gap-2 text-sm hover:underline">
              <span className="break-all">{dep.project}</span><span>{dep.status.replaceAll("_"," ")} · {formatRelativeTimestamp(dep.created_at)}</span>
            </a>)}
        </div>
      </section>
      <h2 id="projects" className="text-lg font-semibold">Projects</h2>
      <div className="grid gap-5 md:grid-cols-3">
        {items.map((item, index) => {
          const { project, primaryEnv, metrics, memoryHistory } = item;
          const tileColor = TILE_ROTATION[index % TILE_ROTATION.length];
          const isFeatured = index === 0;
          const paused = primaryEnv
            ? isEnvironmentPaused(primaryEnv.desired_state, primaryEnv.observed_status)
            : false;
          const removing = primaryEnv?.tombstone || primaryEnv?.observed_status === "deleting";
          const cpuLabel =
            metrics?.cpu_millicores != null ? `${metrics.cpu_millicores} millicores` : "—";
          const memLabel =
            metrics?.memory_mib != null ? `${metrics.memory_mib} MiB` : "—";

          return (
            <article
              key={project.id}
              onClick={() => {
                if (primaryEnv) {
                  router.push(`/environments/${primaryEnv.id}`);
                }
              }}
              className={`bento-tile bento-tile-hover ${tileColor} ${
                isFeatured ? "md:col-span-2" : ""
              } flex min-w-0 cursor-pointer flex-col justify-between gap-4 p-6`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  {primaryEnv ? (
                    <a
                      href={`/environments/${primaryEnv.id}`}
                      onClick={(event) => event.stopPropagation()}
                      className="block truncate text-lg font-semibold text-[#ebf5f7] hover:underline"
                    >
                      {project.slug}
                    </a>
                  ) : (
                    <div className="truncate text-lg font-semibold text-[#ebf5f7]">
                      {project.slug}
                    </div>
                  )}
                  <div className="mt-0.5 text-xs text-muted">
                    {primaryEnv
                      ? formatRelativeTimestamp(primaryEnv.last_observed_at)
                      : "Setting up…"}
                    {item.envCount > 1 ? ` · ${item.envCount} envs` : ""}
                  </div>
                </div>
                {primaryEnv && (
                  <StatusBadge
                    status={primaryEnv.observed_status}
                    stale={primaryEnv.observation_stale}
                  />
                )}
              </div>

              {isFeatured && primaryEnv && (
                <MemoryAreaChart
                  points={memoryHistory?.points || []}
                  compact
                  memoryLimitMib={primaryEnv.memory_limit_mib}
                />
              )}

              {primaryEnv && (
                <div className="bento-inset flex min-w-0 items-center justify-between gap-2 px-3.5 py-2">
                  <a
                    href={primaryEnv.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={(event) => event.stopPropagation()}
                    className="truncate font-mono text-xs text-link-soft hover:underline"
                  >
                    {primaryEnv.url} ↗
                  </a>
                  <button
                    type="button"
                    onClick={(event) => {
                      event.stopPropagation();
                      void handleCopyUrl(primaryEnv.url, project.id);
                    }}
                    className="pill-btn shrink-0 px-2.5 py-1"
                  >
                    {copiedId === project.id ? "Copied" : "Copy"}
                  </button>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-mono text-muted">
                  CPU {cpuLabel} · Memory {memLabel}
                </span>
                <div className="flex items-center gap-1.5">
                  {primaryEnv && !removing && (
                    <button
                      type="button"
                      disabled={busyEnvId === primaryEnv.id}
                      onClick={(event) => {
                        event.stopPropagation();
                        void handleTogglePause(primaryEnv, project.slug);
                      }}
                      className="pill-btn"
                    >
                      {busyEnvId === primaryEnv.id
                        ? "…"
                        : paused
                          ? "Resume"
                          : "Pause"}
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={removing}
                    onClick={(event) => {
                      event.stopPropagation();
                      setPendingRemove(project);
                    }}
                    className="pill-danger"
                  >
                    {removing ? "Removing…" : "Remove"}
                  </button>
                </div>
              </div>
            </article>
          );
        })}

        {items.length === 0 && (
          <p className="text-sm text-muted">Create your first project to deploy an application.</p>
        )}
      </div>

      <NewProjectModal
        open={newModalOpen}
        onClose={() => setNewModalOpen(false)}
        onCreated={loadProjects}
      />

      <ConfirmRemoveModal
        projectName={pendingRemove?.slug || null}
        busy={removeBusy}
        onCancel={() => setPendingRemove(null)}
        onConfirm={() => void handleConfirmRemove()}
      />

      {toast && (
        <div className="bento-tile tile-glass fixed bottom-5 right-5 z-50 rounded-full px-4 py-2 text-xs text-[#e6f2f4]">
          {toast}
        </div>
      )}
    </div>
  );
}
