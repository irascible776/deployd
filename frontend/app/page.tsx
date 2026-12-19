"use client";

import { FormEvent, useEffect, useState } from "react";
import {
  GhostShipEnvironment,
  GhostShipProject,
  requestGhostShipApi,
} from "@/lib/ghostship_api";
import { StatusBadge } from "@/components/status_badge";

interface ProjectWithEnvs extends GhostShipProject {
  environments: GhostShipEnvironment[];
}

export default function HomePage() {
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const [projects, setProjects] = useState<ProjectWithEnvs[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [email, setEmail] = useState("operator@localhost");
  const [password, setPassword] = useState("");

  const [slug, setSlug] = useState("demo-app");
  const [imagePrefix, setImagePrefix] = useState("ghostship-demo-http");
  const [port, setPort] = useState("8000");
  const [readyPath, setReadyPath] = useState("/readyz");

  async function loadProjects() {
    try {
      const list = await requestGhostShipApi<GhostShipProject[]>("/api/v1/projects");
      const withEnvs = await Promise.all(
        list.map(async (project) => {
          const envs = await requestGhostShipApi<GhostShipEnvironment[]>(
            `/api/v1/projects/${project.id}/environments`,
          );
          return { ...project, environments: envs };
        }),
      );
      setProjects(withEnvs);
      setAuthenticated(true);
      setError(null);
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 401) {
        setAuthenticated(false);
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load projects");
    }
  }

  useEffect(() => {
    void loadProjects();
  }, []);

  async function handleLoginSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await requestGhostShipApi("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setPassword("");
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    }
  }

  async function handleCreateProject(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await requestGhostShipApi("/api/v1/projects", {
        method: "POST",
        body: JSON.stringify({
          slug,
          allowed_image_prefix: imagePrefix,
          default_port: Number(port),
          ready_path: readyPath,
          health_path: "/healthz",
        }),
      });
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project");
    }
  }

  if (authenticated === null) {
    return <p className="text-sm text-slate-400">Checking session…</p>;
  }

  if (!authenticated) {
    return (
      <div className="mx-auto mt-12 max-w-sm rounded-xl border border-slate-800 bg-slate-950 p-6">
        <h1 className="mb-1 text-xl font-semibold text-white">Operator Sign In</h1>
        <p className="mb-5 text-xs text-slate-400">
          HTTP-only signed session cookie · single-operator MVP
        </p>
        {error && (
          <div className="mb-3 rounded border border-rose-700/60 bg-rose-950/60 p-2 text-xs text-rose-200">
            {error}
          </div>
        )}
        <form onSubmit={handleLoginSubmit} className="space-y-3">
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="Email"
            className="w-full rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
            required
          />
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Password"
            className="w-full rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white"
            required
          />
          <button
            type="submit"
            className="w-full rounded bg-cyan-500 px-4 py-2 text-sm font-medium text-slate-950 hover:bg-cyan-400"
          >
            Sign In
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-white">Projects & Environments</h1>
          <p className="text-sm text-slate-400">
            Trusted Dockerfile HTTP workloads deployed by immutable @sha256 digest.
          </p>
        </div>
        <button
          type="button"
          onClick={async () => {
            await requestGhostShipApi("/api/v1/auth/logout", { method: "POST" });
            setAuthenticated(false);
          }}
          className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-900"
        >
          Sign out
        </button>
      </div>

      {error && (
        <div className="rounded border border-rose-700/60 bg-rose-950/60 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      <section className="rounded-xl border border-slate-800 bg-slate-950 p-5">
        <h2 className="mb-3 text-sm font-semibold text-white">Register New Project</h2>
        <form onSubmit={handleCreateProject} className="grid gap-3 md:grid-cols-5">
          <input
            value={slug}
            onChange={(e) => setSlug(e.target.value)}
            placeholder="slug (e.g. demo-app)"
            className="rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm"
            required
          />
          <input
            value={imagePrefix}
            onChange={(e) => setImagePrefix(e.target.value)}
            placeholder="Allowed image prefix"
            className="rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm md:col-span-2"
            required
          />
          <input
            value={port}
            onChange={(e) => setPort(e.target.value)}
            placeholder="Port"
            type="number"
            className="rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm"
            required
          />
          <input
            value={readyPath}
            onChange={(e) => setReadyPath(e.target.value)}
            placeholder="/readyz"
            className="rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm"
            required
          />
          <button
            type="submit"
            className="rounded bg-cyan-500 px-4 py-2 text-sm font-medium text-slate-950 hover:bg-cyan-400 md:col-span-5 md:w-fit"
          >
            Create Project
          </button>
        </form>
      </section>

      <section className="space-y-4">
        {projects.length === 0 ? (
          <p className="text-sm text-slate-400">No projects registered yet.</p>
        ) : (
          projects.map((project) => (
            <div
              key={project.id}
              className="rounded-xl border border-slate-800 bg-slate-950 p-5"
            >
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <h3 className="text-lg font-medium text-white">{project.slug}</h3>
                  <p className="text-xs text-slate-400">
                    Prefix: <code>{project.allowed_image_prefix}</code> · Port {project.default_port} · Ready{" "}
                    <code>{project.ready_path}</code>
                  </p>
                </div>
              </div>
              <div className="divide-y divide-slate-800">
                {project.environments.map((env) => (
                  <div
                    key={env.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
                  >
                    <div>
                      <a
                        href={`/environments/${env.id}`}
                        className="font-medium text-cyan-300 hover:underline"
                      >
                        {env.kind} / {env.external_key}
                      </a>
                      <div className="text-xs text-slate-400">
                        {env.url} · ns: <code>{env.namespace}</code> · mode:{" "}
                        <code>{env.scaling_mode}</code> · gen {env.desired_generation}
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      {env.drift_summary.length > 0 && (
                        <span className="rounded bg-amber-950 px-2 py-0.5 text-xs text-amber-300">
                          {env.drift_summary.length} drift
                        </span>
                      )}
                      <StatusBadge status={env.observed_status} stale={env.observation_stale} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))
        )}
      </section>
    </div>
  );
}

