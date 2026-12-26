"use client";

import { FormEvent, useState } from "react";
import { requestGhostShipApi } from "@/lib/ghostship_api";

interface NewProjectModalProps {
  open: boolean;
  onClose: () => void;
  onCreated: () => Promise<void>;
}

export function NewProjectModal({
  open,
  onClose,
  onCreated,
}: NewProjectModalProps) {
  const [slug, setSlug] = useState("");
  const [imagePrefix, setImagePrefix] = useState("");
  const [port, setPort] = useState("8000");
  const [branch, setBranch] = useState("main");
  const [readyPath, setReadyPath] = useState("/readyz");
  const [healthPath, setHealthPath] = useState("/healthz");
  const [repoId, setRepoId] = useState("");
  const [repoFullName, setRepoFullName] = useState("");
  const [prPreviewsEnabled, setPrPreviewsEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const previewSlug =
    slug
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9-]/g, "-") || "my-app";

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await requestGhostShipApi("/api/v1/projects", {
        method: "POST",
        body: JSON.stringify({
          slug: slug.trim().toLowerCase(),
          allowed_image_prefix: imagePrefix.trim(),
          default_port: Number(port),
          production_branch: branch.trim() || "main",
          ready_path: readyPath.trim() || "/readyz",
          health_path: healthPath.trim() || "/healthz",
          repo_id: repoFullName.trim() ? Number(repoId) : null,
          repo_full_name: repoFullName.trim() || null,
          pr_previews_enabled: prPreviewsEnabled,
        }),
      });
      setSlug("");
      setRepoFullName("");
      setPrPreviewsEnabled(false);
      await onCreated();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create project");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: "rgba(8, 14, 18, 0.65)", backdropFilter: "blur(8px)" }}
      onClick={onClose}
    >
      <div
        className="bento-tile tile-lagoon w-full max-w-md space-y-5 p-7"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="space-y-1">
            <h2 className="text-lg font-semibold text-[#ebf5f7]">New project</h2>
            <p className="text-xs text-muted">
              3 quick fields. Defaults handle the rest.
            </p>
          </div>
          <button type="button" onClick={onClose} className="pill-btn">
            Close
          </button>
        </div>

        {error && (
          <div
            className="rounded-2xl px-4 py-2.5 text-xs"
            style={{ background: "rgba(232, 135, 140, 0.18)", color: "#f0b6b8" }}
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-3.5 text-xs">
          <div className="space-y-1.5">
            <label className="block pl-1 text-muted">Project name</label>
            <input
              value={slug}
              onChange={(event) => setSlug(event.target.value)}
              placeholder="my-api"
              className="bento-input"
              required
            />
            <div className="pl-1 text-subtle">
              URL:{" "}
              <span className="font-mono text-link-soft">
                http://{previewSlug}.localtest.me:{process.env.NEXT_PUBLIC_HTTP_PORT || "8080"}
              </span>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="block pl-1 text-muted">Allowed image source</label>
            <p className="text-xs text-muted">Enter the image repository without a tag or digest.
              After creating the project, add secrets and deploy an image built by your CI.</p>
            <input
              value={imagePrefix}
              onChange={(event) => setImagePrefix(event.target.value)}
              placeholder="ghcr.io/you/app"
              className="bento-input font-mono"
              required
            />
          </div>

          <div className="space-y-1.5">
            <label className="block pl-1 text-muted">App port</label>
            <input
              type="number"
              value={port}
              onChange={(event) => setPort(event.target.value)}
              className="bento-input font-mono"
              style={{ maxWidth: 130 }}
              required
            />
          </div>

          <details className="bento-inset px-4 py-3">
            <summary className="cursor-pointer font-medium text-muted">
              Advanced settings
            </summary>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <label className="space-y-1">
                <span className="text-subtle">Branch</span>
                <input
                  value={branch}
                  onChange={(event) => setBranch(event.target.value)}
                  className="bento-input"
                />
              </label>
              <label className="space-y-1">
                <span className="text-subtle">Ready path</span>
                <input
                  value={readyPath}
                  onChange={(event) => setReadyPath(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-subtle">Health path</span>
                <input
                  value={healthPath}
                  onChange={(event) => setHealthPath(event.target.value)}
                  className="bento-input font-mono"
                />
              </label>
              <label className="space-y-1">
                <span className="text-subtle">GitHub repository ID</span>
                <input type="number" min="1" required={!!repoFullName.trim()} value={repoId}
                  onChange={event => setRepoId(event.target.value)} className="bento-input" />
              </label>
              <label className="space-y-1">
                <span className="text-subtle">GitHub repo</span>
                <input
                  value={repoFullName}
                  onChange={(event) => setRepoFullName(event.target.value)}
                  placeholder="owner/repo"
                  className="bento-input font-mono"
                />
              </label>
              <label className="col-span-2 flex cursor-pointer items-center gap-2 pt-1 text-muted">
                <input
                  type="checkbox"
                  checked={prPreviewsEnabled}
                  onChange={(event) => setPrPreviewsEnabled(event.target.checked)}
                />
                Enable PR preview environments
              </label>
            </div>
          </details>

          <button type="submit" disabled={busy} className="pill-primary w-full">
            {busy ? "Creating…" : "Create project"}
          </button>
        </form>
      </div>
    </div>
  );
}

