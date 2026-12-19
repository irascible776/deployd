"use client";

import { useEffect, useState } from "react";
import { DeploymentEventRow, subscribeToDeploymentEventStream } from "@/lib/ghostship_api";

interface LiveLogPanelProps {
  environmentId: string;
  selectedDeploymentId: string | null;
}

export function LiveLogPanel({ environmentId, selectedDeploymentId }: LiveLogPanelProps) {
  const [events, setEvents] = useState<DeploymentEventRow[]>([]);
  const [podLines, setPodLines] = useState<string[]>([]);
  const [podNote, setPodNote] = useState<string>("");
  const [streamError, setStreamError] = useState<string | null>(null);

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
        setEvents((prev) => (prev.some((e) => e.id === incoming.id) ? prev : [...prev, incoming]));
      },
      () => setStreamError("Event stream interrupted — browser will auto-reconnect via Last-Event-ID."),
    );
  }, [selectedDeploymentId]);

  useEffect(() => {
    const source = new EventSource(`/api/v1/environments/${environmentId}/logs?stream=true&tail=100`, {
      withCredentials: true,
    });
    setPodLines([]);
    setPodNote("Pod logs are ephemeral until Loki is enabled; deployment events are durable.");
    source.addEventListener("log", (rawEvent) => {
      try {
        const parsed = JSON.parse((rawEvent as MessageEvent).data) as { line: string };
        setPodLines((prev) => [...prev.slice(-199), parsed.line]);
      } catch {
        // Ignore malformed log frame.
      }
    });
    return () => {
      source.close();
    };
  }, [environmentId]);

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <section className="rounded-lg border border-slate-800 bg-slate-950 p-4">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-white">Deployment Events (Durable SSE)</h3>
          {streamError && <span className="text-xs text-amber-300">{streamError}</span>}
        </div>
        <div className="h-64 overflow-y-auto rounded bg-black/50 p-3 font-mono text-xs text-slate-300 space-y-1.5">
          {events.length === 0 ? (
            <p className="text-slate-500">Select a deployment to stream persisted lifecycle events.</p>
          ) : (
            events.map((event) => (
              <div key={event.id} className="leading-relaxed">
                <span className="text-slate-500">#{event.seq}</span>{" "}
                <span className="text-cyan-400">[{event.event_type}]</span>{" "}
                <span>{event.message}</span>
              </div>
            ))
          )}
        </div>
      </section>

      <section className="rounded-lg border border-slate-800 bg-slate-950 p-4">
        <h3 className="mb-1 text-sm font-semibold text-white">Live Pod Logs (Bounded SSE)</h3>
        <p className="mb-2 text-[11px] text-slate-400">{podNote}</p>
        <div className="h-60 overflow-y-auto rounded bg-black/50 p-3 font-mono text-xs text-slate-300 space-y-0.5">
          {podLines.length === 0 ? (
            <p className="text-slate-500">No live Pod log lines yet.</p>
          ) : (
            podLines.map((line, index) => <div key={index}>{line}</div>)
          )}
        </div>
      </section>
    </div>
  );
}

