"use client";

import { useState } from "react";
import { requestGhostShipApi } from "@/lib/ghostship_api";

interface Preview {
  keys: [string, number][];
  revision: string;
  removed: string[];
  empty: string[];
}

export function EnvImport({ environmentId, project, onSaved }: {
  environmentId: string;
  project: string;
  onSaved: (count: number) => void;
}) {
  const [preview, setPreview] = useState<(Preview & { file: File }) | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [paste, setPaste] = useState("");
  const [replace, setReplace] = useState(false);
  const path = `/api/v1/environments/${environmentId}/variables/import?replace_all=${replace}`;

  async function reviewFile(file: File) {
    setBusy(true);
    setError("");
    setPreview(null);
    try {
      const result = await requestGhostShipApi<Preview>(path, {
        method: "POST", body: file, headers: { "Content-Type": "application/octet-stream" },
      });
      setPaste("");
      setPreview({ ...result, file });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read the file.");
    } finally {
      setBusy(false);
    }
  }

  async function saveSecrets() {
    if (!preview) return;
    setBusy(true);
    setError("");
    try {
      const result = await requestGhostShipApi<{ saved: number }>(path, {
        method: "POST", body: preview.file,
        headers: { "Content-Type": "application/octet-stream", "If-Match": preview.revision },
      });
      setPreview(null);
      setReplace(false);
      onSaved(result.saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save secrets.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="bento-inset space-y-3 p-4 text-sm">
      <h3 className="font-semibold">Import .env</h3>
      <p className="text-xs text-muted">
        Choose a file to review its keys on the server. All values are saved as encrypted
        secrets after confirmation. References like {"${HOST}"} stay literal.
      </p>
      {!preview && <fieldset disabled={busy} className="space-y-3 min-w-0"
        onDragOver={event => event.preventDefault()}
        onDrop={event => {
          event.preventDefault();
          const file = event.dataTransfer.files[0];
          if (file && !busy) void reviewFile(file);
        }}>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={replace} onChange={e => setReplace(e.target.checked)} />
        Replace all runtime variables
      </label>
      <p className="text-xs text-muted">Drop a file here or choose one below. Replacement removes omitted keys after confirmation.</p>
      <input type="file" aria-label="Choose .env file" disabled={busy}
        className="block w-full min-w-0 text-xs file:mr-3 file:rounded-full file:border-0 file:bg-teal-100 file:px-4 file:py-2 file:text-teal-950"
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) void reviewFile(file);
        }} />
      <textarea aria-label="Paste .env" placeholder="Paste .env" autoComplete="off"
        spellCheck={false} className="bento-input font-mono [-webkit-text-security:disc]"
        value={paste} onChange={event => setPaste(event.target.value)} />
      <button type="button" className="pill-btn" disabled={!paste.trim()}
        onClick={() => void reviewFile(new File([paste], "Pasted .env"))}>Review pasted values</button>
      </fieldset>}
      {busy && <p role="status">Processing…</p>}
      {error && <p role="alert" className="text-rose-200">{error}</p>}
      {preview && <>
        <p className="break-all">{project} · Production · {preview.file.name}</p>
        <p>{preview.keys.filter(([, v]) => !v).length} new · {preview.keys.filter(([, v]) => v).length} replaced · {preview.empty.length} empty · {preview.removed.length} removed</p>
        {preview.removed.length > 0 && <p className="break-all text-rose-200">Remove {preview.removed.join(", ")}</p>}
        <ul className="max-h-56 space-y-1 overflow-y-auto text-xs">
          {preview.keys.map(([key, version]) => (
            <li key={key} className="flex justify-between gap-3">
              <code className="break-all">{key}{preview.empty.includes(key) ? " (empty)" : ""}</code>
              <span className="shrink-0">{version ? `Replace v${version}` : "New"}</span>
            </li>
          ))}
        </ul>
        <p className="text-xs text-muted">{replace ? "All omitted keys will be removed." : "Other keys stay unchanged."} Redeploy to apply.</p>
        <div className="flex flex-wrap gap-2">
          <button disabled={busy} className="pill-primary" onClick={saveSecrets}>
            Import {preview.keys.length} {preview.keys.length === 1 ? "secret" : "secrets"}
          </button>
          <button disabled={busy} className="pill-btn" onClick={() => {
            setPreview(null);
            setError("");
          }}>Cancel</button>
        </div>
      </>}
    </div>
  );
}
