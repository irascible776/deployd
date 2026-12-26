"use client";

import { useState } from "react";
import { GhostShipProject, requestGhostShipApi } from "@/lib/ghostship_api";

export function ProjectSettings({ project, onSaved }: {
  project: GhostShipProject;
  onSaved: () => void;
}) {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const args = Object.entries(project.public_build_args).map(([key, value]) => key + "=" + value).join("\n");

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setMessage("");
    try {
      const buildArgs: Record<string, string> = {};
      for (const line of String(fields.get("arguments")).split(/\r?\n/)) {
        if (!line.trim()) continue;
        const index = line.indexOf("=");
        const key = line.slice(0, index).trim();
        if (index < 1 || !key.startsWith("NEXT_PUBLIC_") || Object.hasOwn(buildArgs, key)) {
          throw new Error("Use one unique NEXT_PUBLIC_NAME=value per line.");
        }
        buildArgs[key] = line.slice(index + 1);
      }
      fields.delete("arguments");
      await requestGhostShipApi("/api/v1/projects/" + project.id, {
        method: "PATCH",
        body: JSON.stringify({
          ...Object.fromEntries(fields),
          default_port: Number(fields.get("default_port")),
          rollout_timeout_seconds: Number(fields.get("rollout_timeout_seconds")),
          public_build_args: buildArgs,
        }),
      });
      setMessage("Settings saved. Redeploy for runtime changes. Copy public arguments to CI and rebuild for build changes.");
      onSaved();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  return <form onSubmit={save} className="bento-tile tile-glass space-y-5 p-6 text-sm">
    <h2 className="text-lg font-semibold">Project settings</h2>
    <p className="text-muted">These defaults apply to future releases. Manage private dependencies in Networking and CPU and memory below.</p>
    <div className="grid gap-4 sm:grid-cols-2">
      {([
        ["default_port", "Container port"], ["ready_path", "Readiness path"],
        ["health_path", "Health path"], ["rollout_timeout_seconds", "Rollout timeout (seconds)"],
        ["production_branch", "Production branch"], ["allowed_image_prefix", "Image prefix"],
        ["dockerfile_path", "Dockerfile path"], ["build_context", "Build context"],
      ] as const).map(([name, label]) => (
        <label key={name}>{label}
          <input className="bento-input mt-1" name={name} defaultValue={project[name]} required
            type={typeof project[name] === "number" ? "number" : "text"} />
        </label>
      ))}
    </div>
    <label className="block">Public build arguments
      <textarea name="arguments" className="bento-input mt-1 font-mono" rows={4}
        defaultValue={args} placeholder="NEXT_PUBLIC_API_URL=https://api.example.com" />
    </label>
    <p className="text-muted">Anyone can read these values in the browser bundle. Never enter credentials here. Copy these lines to the GitHub Actions repository variable DEPLOYD_PUBLIC_BUILD_ARGS and match the Dockerfile and build context in your workflow. Rebuild the image, then deploy its new digest. Saving here does not modify GitHub.</p>
    <button className="pill-primary" disabled={busy}>Save settings</button>
    {message && <p role="status">{message}</p>}
  </form>;
}
