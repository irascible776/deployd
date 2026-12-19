export interface GhostShipProject {
  id: string;
  owner_id: string;
  slug: string;
  repo_id: number | null;
  repo_full_name: string | null;
  production_branch: string;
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

export function formatObservedEnvironmentStatus(status: string, stale: boolean): string {
  const base = status.replaceAll("_", " ").toUpperCase();
  return stale ? `${base} (STALE)` : base;
}

export async function requestGhostShipApi<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(path, {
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

