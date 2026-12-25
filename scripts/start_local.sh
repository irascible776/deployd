#!/usr/bin/env bash
set -euo pipefail

# Single-command launcher for local GhostShip / deployd development.
# Starts k3d, PostgreSQL, migrations, in-cluster control plane, and the Next.js UI.

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLUSTER_NAME="${GHOSTSHIP_CLUSTER_NAME:-ghostship}"
HTTP_PORT="${GHOSTSHIP_HTTP_PORT:-8080}"
POSTGRES_CONTAINER="${GHOSTSHIP_POSTGRES_CONTAINER:-ghostship-postgres}"
POSTGRES_DB="${GHOSTSHIP_POSTGRES_DB:-ghostship}"
POSTGRES_USER="${GHOSTSHIP_POSTGRES_USER:-ghostship}"
API_URL="http://api.ghostship.localtest.me:${HTTP_PORT}"
PLATFORM_NAMESPACE="gs-platform"
UI_PORT="${GHOSTSHIP_UI_PORT:-3000}"

require_command() {
  local name="$1"
  if ! command -v "$name" >/dev/null 2>&1; then
    echo "ERROR: Required command '$name' is not installed on PATH." >&2
    exit 1
  fi
}

require_real_docker() {
  require_command "docker"
  local docker_path
  docker_path="$(command -v docker)"
  if file "$docker_path" 2>/dev/null | grep -qi "shell script"; then
    echo "ERROR: '$docker_path' is a shell script shim, not real Docker Engine." >&2
    exit 1
  fi
  if ! docker info >/dev/null 2>&1; then
    echo "ERROR: Docker daemon is not running or not accessible." >&2
    exit 1
  fi
}

ensure_k3d_cluster_running() {
  local cluster_exists=false
  if k3d cluster list 2>/dev/null | awk '{print $1}' | grep -qx "$CLUSTER_NAME"; then
    cluster_exists=true
  fi

  if [ "$cluster_exists" = true ]; then
    local server_running
    server_running="$(docker inspect -f '{{.State.Running}}' "k3d-${CLUSTER_NAME}-server-0" 2>/dev/null || echo "false")"
    if [ "$server_running" != "true" ]; then
      echo "Starting stopped k3d cluster '$CLUSTER_NAME'..."
      k3d cluster start "$CLUSTER_NAME"
    fi
    kubectl config use-context "k3d-${CLUSTER_NAME}" >/dev/null
    kubectl wait --for=condition=Ready node --all --timeout=120s >/dev/null
    kubectl rollout status deployment/traefik -n kube-system --timeout=120s >/dev/null
  else
    "$REPO_ROOT/infra/local/start_local_cluster.sh"
  fi
}

ensure_postgres_running() {
  if ! docker container inspect "$POSTGRES_CONTAINER" >/dev/null 2>&1; then
    echo "ERROR: Postgres container '$POSTGRES_CONTAINER' does not exist." >&2
    echo "Create a postgres:16-alpine container named '$POSTGRES_CONTAINER' on 127.0.0.1:5433 first." >&2
    exit 1
  fi

  local pg_running
  pg_running="$(docker inspect -f '{{.State.Running}}' "$POSTGRES_CONTAINER")"
  if [ "$pg_running" != "true" ]; then
    echo "Starting PostgreSQL container '$POSTGRES_CONTAINER'..."
    docker start "$POSTGRES_CONTAINER" >/dev/null
  fi

  local k3d_network="k3d-${CLUSTER_NAME}"
  if ! docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$POSTGRES_CONTAINER" | grep -qw "$k3d_network"; then
    echo "Connecting '$POSTGRES_CONTAINER' to Docker network '$k3d_network'..."
    docker network connect "$k3d_network" "$POSTGRES_CONTAINER"
  fi

  echo "Waiting for PostgreSQL readiness..."
  for _ in $(seq 1 30); do
    if docker exec "$POSTGRES_CONTAINER" pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "ERROR: PostgreSQL did not become ready within 30s." >&2
  exit 1
}

run_database_migrations() {
  if [ ! -x "$REPO_ROOT/backend/.venv/bin/alembic" ]; then
    echo "ERROR: backend/.venv/bin/alembic not found. Set up backend/.venv first." >&2
    exit 1
  fi
  echo "Checking database migrations..."
  (cd "$REPO_ROOT/backend" && .venv/bin/alembic upgrade head)
}

import_local_images_if_needed() {
  local failing_pods
  failing_pods="$(kubectl get pods -n "$PLATFORM_NAMESPACE" --no-headers 2>/dev/null | grep -E 'ImagePullBackOff|ErrImagePull' || true)"
  if [ -z "$failing_pods" ]; then
    return 0
  fi

  local images_to_import=()
  for img in ghostship-backend:v1 ghostship-wake-gateway:v1 ghostship-demo-http:v1; do
    if docker image inspect "$img" >/dev/null 2>&1; then
      images_to_import+=("$img")
    fi
  done

  if [ "${#images_to_import[@]}" -eq 0 ]; then
    echo "WARN: Some pods cannot pull images, and no local ghostship images were found." >&2
    return 0
  fi

  echo "Importing local Docker images into k3d ($CLUSTER_NAME): ${images_to_import[*]}"
  k3d image import "${images_to_import[@]}" -c "$CLUSTER_NAME"

  if kubectl get namespace "$PLATFORM_NAMESPACE" >/dev/null 2>&1; then
    kubectl rollout restart deployment -n "$PLATFORM_NAMESPACE" >/dev/null
  fi
}

wait_for_control_plane() {
  if ! kubectl get deployment ghostship-api -n "$PLATFORM_NAMESPACE" >/dev/null 2>&1; then
    echo "ERROR: deployment/ghostship-api not found in namespace '$PLATFORM_NAMESPACE'." >&2
    echo "Apply infra/local/platform_live.yaml (or install the Helm chart) first." >&2
    exit 1
  fi

  echo "Waiting for control-plane deployments in '$PLATFORM_NAMESPACE'..."
  kubectl rollout status deployment/ghostship-api -n "$PLATFORM_NAMESPACE" --timeout=120s
  kubectl rollout status deployment/ghostship-worker -n "$PLATFORM_NAMESPACE" --timeout=120s
  if kubectl get deployment wake-gateway -n "$PLATFORM_NAMESPACE" >/dev/null 2>&1; then
    kubectl rollout status deployment/wake-gateway -n "$PLATFORM_NAMESPACE" --timeout=120s
  fi

  echo "Waiting for API readiness at ${API_URL}/readyz..."
  for _ in $(seq 1 30); do
    if curl -fsS "${API_URL}/readyz" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "ERROR: Control plane API did not become ready at ${API_URL}/readyz." >&2
  exit 1
}

main() {
  require_real_docker
  require_command "k3d"
  require_command "kubectl"
  require_command "curl"
  require_command "npm"

  ensure_k3d_cluster_running
  ensure_postgres_running
  run_database_migrations
  import_local_images_if_needed
  wait_for_control_plane

  echo ""
  echo "GhostShip local stack is ready:"
  echo "  Deploy UI:       http://localhost:${UI_PORT}"
  echo "  Admin Analytics: http://grafana.localtest.me:${HTTP_PORT}"
  echo ""
  echo "Press Ctrl+C to stop the UI."
  echo "To pause cluster + DB later: k3d cluster stop ${CLUSTER_NAME} && docker stop ${POSTGRES_CONTAINER}"
  echo ""

  if curl -fsS "http://127.0.0.1:${UI_PORT}" >/dev/null 2>&1; then
    echo "Deploy UI is already running at http://localhost:${UI_PORT}"
    exit 0
  fi

  if [ ! -d "$REPO_ROOT/frontend/node_modules" ]; then
    echo "ERROR: frontend/node_modules not found. Run 'cd frontend && npm install' first." >&2
    exit 1
  fi

  cd "$REPO_ROOT/frontend"
  exec env GHOSTSHIP_API_ORIGIN="$API_URL" ./node_modules/.bin/next dev --port "$UI_PORT"
}

main "$@"
