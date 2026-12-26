"use client";

import { useEffect, useState } from "react";
import {
  GhostShipEnvironment,
  GhostShipProject,
  requestGhostShipApi,
} from "@/lib/ghostship_api";

interface CallerOption {
  id: string;
  label: string;
}

export function NetworkLinks({
  environment,
  onSaved,
}: {
  environment: GhostShipEnvironment;
  onSaved: () => void;
}) {
  const [options, setOptions] = useState<CallerOption[]>([]);
  const [selected, setSelected] = useState<string[]>(
    environment.allowed_caller_environment_ids || [],
  );
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function loadCallers() {
      try {
        const projects = await requestGhostShipApi<GhostShipProject[]>("/api/v1/projects");
        const environments = await Promise.all(
          projects.map(async (project) => ({
            project,
            rows: await requestGhostShipApi<GhostShipEnvironment[]>(
              `/api/v1/projects/${project.id}/environments`,
            ),
          })),
        );
        if (cancelled) return;
        setLoaded(true);
        setOptions(environments.flatMap(({ project, rows }) =>
          rows.filter((row) => row.kind === "production" && row.id !== environment.id && !row.tombstone)
            .map((row) => ({ id: row.id, label: project.slug })),
        ));
      } catch (error) {
        if (!cancelled) setMessage(error instanceof Error ? error.message : "Could not load projects");
      }
    }
    void loadCallers();
    return () => { cancelled = true; };
  }, [environment.id]);

  async function saveLinks() {
    setBusy(true);
    setMessage("");
    try {
      const result = await requestGhostShipApi<{ status: string }>(
        `/api/v1/environments/${environment.id}/network`,
        { method: "PUT", body: JSON.stringify({ allowed_caller_environment_ids: selected.filter(id => options.some(option => option.id === id)) }) },
      );
      setMessage(result.status === "queued" ? "Saved. Network change queued. Check Queue for completion." : result.status === "unchanged" ? "Access already saved." : "Saved for the next deployment.");
      onSaved();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save network rule");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="bento-tile tile-glass space-y-5 p-6">
      <div>
        <h2 className="text-lg font-semibold">Networking</h2>
        <p className="text-sm text-muted">Use the public URL in your browser. For server requests inside the cluster, grant access below and set the calling app’s backend URL to the internal address. Browser code cannot use this address.</p>
      </div>
      <div className="space-y-2 text-sm">
        <p>Public URL <code className="break-all">{environment.url}</code></p>
        <p>Internal URL <code className="break-all">{environment.internal_url}</code></p>
      </div>
      {environment.kind === "production" ? (
        <div className="space-y-3">
          <h3 className="font-medium">Allow these deployed applications to call this one</h3>
          {options.length === 0 && <p className="text-sm text-muted">{loaded ? "No other production applications are available." : "Loading applications…"}</p>}
          {options.map((option) => (
            <label key={option.id} className="flex items-center gap-2 text-sm">
              <input type="checkbox" disabled={busy} checked={selected.includes(option.id)} onChange={(event) =>
                setSelected((current) => event.target.checked
                  ? [...current, option.id]
                  : current.filter((id) => id !== option.id))
              } />
              {option.label}
            </label>
          ))}
          <button type="button" className="pill-primary" disabled={busy || !loaded} onClick={() => void saveLinks()}>
            {busy ? "Saving…" : "Save access"}
          </button>
        </div>
      ) : <p className="text-sm text-muted">Preview environments cannot receive private project links.</p>}
      {message && <p role="status" className="text-sm text-muted">{message}</p>}
    </section>
  );
}
