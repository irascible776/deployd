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
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [stateFilter, setStateFilter] = useState<string>("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadJobs = useCallback(async () => {
    try {
      const query = stateFilter ? `?state=${encodeURIComponent(stateFilter)}` : "";
      const data = await requestGhostShipApi<JobRow[]>(`/api/v1/jobs${query}`);
      setJobs(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load jobs");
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
      setMessage(`Requeued dead-letter job ${jobId.slice(0, 8)}`);
      await loadJobs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Retry failed");
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white">Job Queue & Dead-Letter Inspector</h1>
          <p className="text-xs text-slate-400">
            PostgreSQL durable queue (`FOR UPDATE SKIP LOCKED`), lease epochs, attempts, and manual retries.
          </p>
        </div>
        <select
          value={stateFilter}
          onChange={(e) => setStateFilter(e.target.value)}
          className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs"
        >
          <option value="">All states</option>
          <option value="queued">Queued</option>
          <option value="running">Running</option>
          <option value="succeeded">Succeeded</option>
          <option value="failed">Failed</option>
          <option value="dead_letter">Dead letter</option>
          <option value="cancelled">Cancelled</option>
        </select>
      </div>

      {message && <div className="rounded border border-emerald-700/60 bg-emerald-950/50 p-3 text-xs text-emerald-200">{message}</div>}
      {error && <div className="rounded border border-rose-700/60 bg-rose-950/50 p-3 text-xs text-rose-200">{error}</div>}

      <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 text-slate-400">
            <tr>
              <th className="px-3 py-2">Type</th>
              <th className="px-3 py-2">State</th>
              <th className="px-3 py-2">Gen / Epoch</th>
              <th className="px-3 py-2">Attempts</th>
              <th className="px-3 py-2">Worker</th>
              <th className="px-3 py-2">Error</th>
              <th className="px-3 py-2">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800">
            {jobs.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-6 text-center text-slate-500">
                  No jobs match this filter.
                </td>
              </tr>
            ) : (
              jobs.map((job) => (
                <tr key={job.id}>
                  <td className="px-3 py-2 font-mono">{job.job_type}</td>
                  <td className="px-3 py-2"><StatusBadge status={job.state} /></td>
                  <td className="px-3 py-2 font-mono">g{job.generation} / e{job.lease_epoch}</td>
                  <td className="px-3 py-2 font-mono">{job.attempt}/{job.max_attempts}</td>
                  <td className="px-3 py-2 font-mono text-slate-400">{job.lease_owner || "—"}</td>
                  <td className="px-3 py-2 text-rose-300">{job.last_error_code ? `${job.last_error_code}: ${job.last_error || ""}` : "—"}</td>
                  <td className="px-3 py-2">
                    {job.state === "dead_letter" ? (
                      <button
                        onClick={() => void handleRetry(job.id)}
                        className="rounded border border-cyan-600 px-2 py-0.5 text-cyan-200 hover:bg-cyan-950/60"
                      >
                        Retry
                      </button>
                    ) : (
                      <a href={`/environments/${job.environment_id}`} className="text-cyan-400 hover:underline">
                        Env →
                      </a>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

