export interface GhostShipProject {
  id: string;
  owner_id: string;
  slug: string;
  repo_id: number | null;
  repo_full_name: string | null;
  production_branch: string;
  rollout_timeout_seconds: number;
  public_build_args: Record<string, string>;
  dockerfile_path: string;
  build_context: string;
  allowed_image_prefix: string;
  default_port: number;
  ready_path: string;
  health_path: string;
  auto_deploy: boolean;
  pr_previews_enabled: boolean;
  created_at: string | null;
}

export interface DriftItem {
  field: string;
  desired: unknown;
  actual: unknown;
  severity: string;
}

export interface GhostShipEnvironment {
  id: string;
  project_id: string;
  kind: "production" | "preview";
  external_key: string;
  pr_number: number | null;
  namespace: string;
  hostname: string;
  url: string;
  internal_url: string;
  pending_variables?: string[];
  allowed_caller_environment_ids: string[];
  desired_state: string;
  desired_sha: string | null;
  desired_revision_id: string | null;
  active_revision_id: string | null;
  desired_generation: number;
  observed_generation: number;
  observed_status: string;
  observation_stale: boolean;
  last_observed_at: string | null;
  tombstone: boolean;
  auto_repair_drift: boolean;
  drift_summary: DriftItem[];
  cpu_request_millicores: number;
  cpu_limit_millicores: number;
  memory_request_mib: number;
  memory_limit_mib: number;
  desired_replicas: number;
  scaling_mode: "fixed" | "hibernate" | "hpa";
  hpa_min_replicas: number;
  hpa_max_replicas: number;
  hpa_target_cpu_percent: number;
  idle_threshold_seconds: number;
  wake_epoch: number;
  in_flight_requests: number;
  last_activity_at: string | null;
}

export interface GhostShipDeployment {
  id: string;
  environment_id: string;
  revision_id: string;
  previous_revision_id: string | null;
  generation: number;
  status: string;
  cause: string;
  actor: string;
  error_code: string | null;
  error_reason: string | null;
  rollback_status: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
}

export interface GhostShipRevision {
  id: string;
  image_ref: string;
  commit_sha: string | null;
  known_good: boolean;
  changed_fields?: string[];
  verified_at: string | null;
  created_at: string | null;
}

export interface DeploymentEventRow {
  id: number;
  seq: number;
  severity: string;
  event_type: string;
  message: string;
  detail: Record<string, unknown>;
  created_at: string | null;
}

export interface EnvironmentVariableRow {
  key: string;
  kind: "config" | "secret";
  version: number;
  value: string | null;
}

export interface EnvironmentMetricsSummary {
  status: "ok" | "unavailable";
  namespace: string;
  cpu_millicores: number | null;
  memory_mib: number | null;
  requests_per_second: number | null;
  http_5xx_ratio: number | null;
  pod_restarts: number | null;
}

export interface EnvironmentMemoryHistoryPoint {
  timestamp: number;
  memory_mib: number;
}

export interface EnvironmentMemoryHistory {
  status: "ok" | "unavailable";
  namespace: string;
  window_seconds: number;
  step_seconds: number;
  points: EnvironmentMemoryHistoryPoint[];
}

export const GRAFANA_URL =
  process.env.NEXT_PUBLIC_GRAFANA_URL || "http://grafana.localtest.me:8080";

export function isEnvironmentPaused(
  desiredState: string,
  observedStatus: string,
): boolean {
  return (
    desiredState === "stopped" ||
    desiredState === "sleeping" ||
    observedStatus === "stopped" ||
    observedStatus === "sleeping"
  );
}

export function formatObservedEnvironmentStatus(status: string, stale: boolean): string {
  const friendlyMap: Record<string, string> = {
    running: "Running",
    active: "Running",
    succeeded: "Succeeded",
    stopped: "Paused",
    sleeping: "Sleeping",
    updating: "Updating",
    deploying: "Deploying",
    verifying: "Checking",
    waking: "Waking",
    queued: "Queued",
    pending: "Pending",
    deleting: "Removing",
    deleted: "Removed",
    failed: "Failed",
    degraded: "Degraded",
    rolled_back: "Rolled back",
    rollback_failed: "Rollback failed",
    dead_letter: "Needs retry",
    cancelled: "Cancelled",
  };
  const label = friendlyMap[status] || status.replaceAll("_", " ");
  return stale ? `${label} (stale)` : label;
}

export function formatRelativeTimestamp(iso: string | null): string {
  if (!iso) return "Not updated yet";
  const parsedMs = Date.parse(iso);
  if (Number.isNaN(parsedMs)) return "Recently";
  const diffSeconds = Math.max(0, Math.floor((Date.now() - parsedMs) / 1000));
  if (diffSeconds < 60) return "Updated just now";
  const diffMinutes = Math.floor(diffSeconds / 60);
  if (diffMinutes < 60) return `Updated ${diffMinutes}m ago`;
  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) return `Updated ${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  return `Updated ${diffDays}d ago`;
}

export function buildSmoothSplinePath(
  coords: Array<{ x: number; y: number }>,
): string {
  if (coords.length === 0) return "";
  if (coords.length === 1) return `M${coords[0].x},${coords[0].y}`;
  let d = `M${coords[0].x.toFixed(1)},${coords[0].y.toFixed(1)}`;
  for (let i = 0; i < coords.length - 1; i += 1) {
    const p0 = coords[Math.max(0, i - 1)];
    const p1 = coords[i];
    const p2 = coords[i + 1];
    const p3 = coords[Math.min(coords.length - 1, i + 2)];
    const cp1x = p1.x + (p2.x - p0.x) / 6;
    const cp1y = p1.y + (p2.y - p0.y) / 6;
    const cp2x = p2.x - (p3.x - p1.x) / 6;
    const cp2y = p2.y - (p3.y - p1.y) / 6;
    d += ` C${cp1x.toFixed(1)},${cp1y.toFixed(1)} ${cp2x.toFixed(1)},${cp2y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
  }
  return d;
}

export async function requestGhostShipApi<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(path, {
    signal: AbortSignal.timeout(15000),
    ...options,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });

  if (!response.ok) {
    let errorMessage = `HTTP ${response.status}`;
    try {
      const data = await response.json();
      errorMessage = data.detail || data.error_code || errorMessage;
    } catch {
      // Keep fallback HTTP status text when response body is not JSON.
    }
    const error = new Error(errorMessage) as Error & { status?: number };
    error.status = response.status;
    throw error;
  }

  return (await response.json()) as T;
}

export function subscribeToDeploymentEventStream(
  deploymentId: string,
  onEvent: (event: DeploymentEventRow) => void,
  onError: () => void,
): () => void {
  const source = new EventSource(`/api/v1/deployments/${deploymentId}/events?stream=true`, {
    withCredentials: true,
  });

  const handleMessage = (rawEvent: MessageEvent) => {
    try {
      const parsed = JSON.parse(rawEvent.data) as DeploymentEventRow;
      onEvent(parsed);
    } catch {
      // Ignore malformed SSE frames.
    }
  };

  source.onmessage = handleMessage;
  const knownTypes = [
    "deployment_queued",
    "deploy_apply_started",
    "rollout_verifying",
    "deployment_active",
    "rollout_failed",
    "rollback_started",
    "rolled_back",
    "rollback_failed",
    "deployment_superseded",
  ];
  for (const eventName of knownTypes) {
    source.addEventListener(eventName, handleMessage as EventListener);
  }
  source.onerror = () => {
    onError();
  };

  return () => {
    source.close();
  };
}

