"use client";

import { useCallback, useEffect, useState } from "react";
import { requestGhostShipApi } from "@/lib/ghostship_api";
import { StatusBadge } from "@/components/status_badge";

interface JobRow {
  id: string;
  environment_id: string;
  deployment_id: string | null;
  job_type: string;
  generation: number;
  state: string;
  attempt: number;
  max_attempts: number;
  lease_owner: string | null;
  lease_epoch: number;
  last_error_code: string | null;
  last_error: string | null;
  created_at: string | null;
}

export default function JobsPage() {
  const [loaded, setLoaded] = useState(false);
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [stateFilter, setStateFilter] = useState<string>("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadJobs = useCallback(async () => {
    try {
      const query = stateFilter ? `?state=${encodeURIComponent(stateFilter)}` : "";
      const data = await requestGhostShipApi<JobRow[]>(`/api/v1/jobs${query}`);
      setJobs(data);
      setLoaded(true);
      setError(null);
    } catch (err) {
      setLoaded(false);
      const reason = err instanceof Error ? err.message : "Connection failed";
      setError(`Could not load the queue. ${reason}`);
    }
  }, [stateFilter]);

  useEffect(() => {
    void loadJobs();
    const timer = setInterval(() => void loadJobs(), 4000);
    return () => clearInterval(timer);
  }, [loadJobs]);

  async function handleRetry(jobId: string) {
    setError(null);
    try {
      await requestGhostShipApi(`/api/v1/jobs/${jobId}/retry`, { method: "POST" });
      setMessage(`Requeued job ${jobId.slice(0, 8)}`);
      await loadJobs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Retry failed");
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 px-1">
        <div className="space-y-0.5">
          <h1 className="text-2xl font-semibold tracking-tight text-[#e6f2f4]">
            Queue
          </h1>
          <p className="text-xs text-muted">
            Background deployment, wake, and cleanup jobs.
          </p>
        </div>

        <select
          value={stateFilter}
          onChange={(event) => setStateFilter(event.target.value)}
          className="bento-input rounded-full py-2 text-xs"
          style={{ width: "auto" }}
        >
          <option value="">All states</option>
          <option value="queued">Queued</option>
          <option value="running">Running</option>
          <option value="succeeded">Succeeded</option>
          <option value="failed">Failed</option>
          <option value="dead_letter">Needs retry</option>
          <option value="cancelled">Cancelled</option>
        </select>
      </div>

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
          <span role="alert">{error}</span>
          <button className="pill-btn ml-3" onClick={() => void loadJobs()}>Reload queue</button>
        </div>
      )}

      {!loaded && !error && <p role="status">Loading jobs…</p>}
      {loaded && <section className="bento-tile tile-glass space-y-2 p-5">
        {jobs.length === 0 ? (
          <p className="py-8 text-center text-xs text-subtle">
            {stateFilter ? "No jobs match this filter." : "No jobs yet."}
          </p>
        ) : (
          jobs.map((job) => (
            <div
              key={job.id}
              className="bento-inset flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
            >
              <div className="min-w-0 space-y-0.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono font-medium text-[#e6f2f4]">
                    {job.job_type}
                  </span>
                  <span className="font-mono text-subtle">
                    gen {job.generation} · attempt {job.attempt}/{job.max_attempts}
                  </span>
                </div>
                {job.last_error_code && (
                  <div style={{ color: "#f0b6b8" }}>
                    {job.last_error_code}: {job.last_error || ""}
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2">
                <StatusBadge status={job.state} />
                {job.state === "dead_letter" ? (
                  <button
                    type="button"
                    onClick={() => void handleRetry(job.id)}
                    className="pill-primary px-3 py-1 text-xs"
                  >
                    Retry
                  </button>
                ) : (
                  <a
                    href={`/environments/${job.environment_id}`}
                    className="pill-btn"
                  >
                    Open →
                  </a>
                )}
              </div>
            </div>
          ))
        )}
      </section>}
    </div>
  );
}
