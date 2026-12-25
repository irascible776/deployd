"use client";

import { useEffect, useState } from "react";
import {
  DeploymentEventRow,
  GhostShipDeployment,
  subscribeToDeploymentEventStream,
} from "@/lib/ghostship_api";

interface LiveLogPanelProps {
  environmentId: string;
  deployments: GhostShipDeployment[];
  selectedDeploymentId: string | null;
  onSelectDeployment: (deploymentId: string) => void;
}

export function LiveLogPanel({
  environmentId,
  deployments,
  selectedDeploymentId,
  onSelectDeployment,
}: LiveLogPanelProps) {
  const [logMode, setLogMode] = useState<"app" | "events">("app");
  const [showPrevious, setShowPrevious] = useState(false);
  const [events, setEvents] = useState<DeploymentEventRow[]>([]);
  const [podLines, setPodLines] = useState<string[]>([]);
  const [podStatusNote, setPodStatusNote] = useState<string>("");
  const [streamError, setStreamError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!selectedDeploymentId) {
      setEvents([]);
      return;
    }
    setEvents([]);
    setStreamError(null);
    return subscribeToDeploymentEventStream(
      selectedDeploymentId,
      (incoming) => {
        setEvents((prev) =>
          prev.some((row) => row.id === incoming.id) ? prev : [...prev, incoming],
        );
      },
      () =>
        setStreamError(
          "Event stream interrupted — reconnecting automatically.",
        ),
    );
  }, [selectedDeploymentId]);

  useEffect(() => {
    const query = `stream=true&tail=150&previous=${showPrevious ? "true" : "false"}`;
    const source = new EventSource(
      `/api/v1/environments/${environmentId}/logs?${query}`,
      { withCredentials: true },
    );
    setPodLines([]);
    setPodStatusNote("");
    source.addEventListener("log", (rawEvent) => {
      try {
        const parsed = JSON.parse((rawEvent as MessageEvent).data) as { line: string };
        setPodLines((prev) => [...prev.slice(-199), parsed.line]);
      } catch {
        // Ignore malformed log frame.
      }
    });
    source.onerror = () => {
      setPodStatusNote("No live container logs available right now (app may be paused or restarting).");
    };
    return () => {
      source.close();
    };
  }, [environmentId, showPrevious]);

  async function handleCopy() {
    const text =
      logMode === "app"
        ? podLines.join("\n")
        : events.map((event) => `#${event.seq} [${event.event_type}] ${event.message}`).join("\n");
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard may be unavailable in restricted contexts.
    }
  }

  return (
    <section className="bento-tile tile-glass space-y-4 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="bento-inset inline-flex gap-1 rounded-full p-1">
          <button
            type="button"
            onClick={() => setLogMode("app")}
            className={`bento-tab ${logMode === "app" ? "bento-tab-active" : ""}`}
          >
            App logs
          </button>
          <button
            type="button"
            onClick={() => setLogMode("events")}
            className={`bento-tab ${logMode === "events" ? "bento-tab-active" : ""}`}
          >
            Deploy events
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
          {logMode === "app" ? (
            <label className="flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={showPrevious}
                onChange={(event) => setShowPrevious(event.target.checked)}
              />
              Previous crash
            </label>
          ) : (
            deployments.length > 0 && (
              <select
                value={selectedDeploymentId || ""}
                onChange={(event) => onSelectDeployment(event.target.value)}
                className="bento-input py-1.5 text-xs"
                style={{ width: "auto" }}
              >
                {deployments.map((dep) => (
                  <option key={dep.id} value={dep.id}>
                    {dep.cause.replaceAll("_", " ")} · gen {dep.generation} ({dep.status})
                  </option>
                ))}
              </select>
            )
          )}
          <button type="button" onClick={() => void handleCopy()} className="pill-btn">
            {copied ? "Copied" : "Copy"}
          </button>
        </div>
      </div>

      {logMode === "events" && streamError && (
        <p className="text-xs" style={{ color: "#edd0ad" }}>
          {streamError}
        </p>
      )}

      <div className="bento-inset max-h-80 min-h-[180px] space-y-1 overflow-auto p-4 font-mono text-xs leading-7 text-muted">
        {logMode === "app" ? (
          podLines.length === 0 ? (
            <p className="text-subtle">
              {podStatusNote || "Waiting for app log lines…"}
            </p>
          ) : (
            podLines.map((line, index) => (
              <div key={index} className="whitespace-pre-wrap break-all">
                {line}
              </div>
            ))
          )
        ) : events.length === 0 ? (
          <p className="text-subtle">
            {selectedDeploymentId
              ? "No events recorded yet for this deploy."
              : "Trigger a deploy to see saved lifecycle events."}
          </p>
        ) : (
          events.map((event) => (
            <div key={event.id} className="whitespace-pre-wrap break-words">
              <span className="text-subtle">#{event.seq}</span>{" "}
              <span className="text-link-soft">{event.event_type}</span>{" "}
              <span className="text-[#dce9eb]">{event.message}</span>
            </div>
          ))
        )}
      </div>

      <p className="pl-1 text-xs text-subtle">
        {logMode === "app"
          ? "App logs reset when a container restarts. Switch to Deploy events for permanent history."
          : "Deploy events are saved in PostgreSQL and survive restarts."}
      </p>
    </section>
  );
}
