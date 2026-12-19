#!/usr/bin/env bash
set -euo pipefail

CLUSTER_NAME="${GHOSTSHIP_CLUSTER_NAME:-ghostship}"
HTTP_PORT="${GHOSTSHIP_HTTP_PORT:-8080}"
HTTPS_PORT="${GHOSTSHIP_HTTPS_PORT:-8443}"

require_real_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: 'docker' was not found on PATH. Install Docker Engine first." >&2
    exit 1
  fi

  local docker_path
  docker_path="$(command -v docker)"
  if file "$docker_path" 2>/dev/null | grep -qi "shell script"; then
    echo "ERROR: '$docker_path' is a shell script shim, not real Docker Engine." >&2
    echo "Install Docker Engine (/usr/bin/docker) and ensure the shim does not shadow it." >&2
    exit 1
  fi

  if ! docker info >/dev/null 2>&1; then
    echo "ERROR: Docker daemon is not reachable. Start Docker or check group permissions." >&2
    exit 1
  fi
}

require_tool() {
  local tool="$1"
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "ERROR: Required tool '$tool' is missing from PATH." >&2
    exit 1
  fi
}

main() {
  require_real_docker
  require_tool "k3d"
  require_tool "kubectl"

  if k3d cluster list 2>/dev/null | awk '{print $1}' | grep -qx "$CLUSTER_NAME"; then
    echo "Cluster '$CLUSTER_NAME' already exists. Switching context..."
    kubectl config use-context "k3d-${CLUSTER_NAME}"
  else
    echo "Creating k3d cluster '$CLUSTER_NAME' (HTTP :${HTTP_PORT}, HTTPS :${HTTPS_PORT})..."
    k3d cluster create "$CLUSTER_NAME" \
      --servers 1 \
      --agents 0 \
      -p "${HTTP_PORT}:80@loadbalancer" \
      -p "${HTTPS_PORT}:443@loadbalancer" \
      --wait
  fi

  echo "Waiting for node to become Ready..."
  kubectl wait --for=condition=Ready node --all --timeout=120s

  echo "Waiting for Traefik deployment to be created by K3s..."
  local waited=0
  while ! kubectl get deployment/traefik -n kube-system >/dev/null 2>&1; do
    if (( waited >= 120 )); then
      echo "ERROR: deployment/traefik did not appear in kube-system within 120s." >&2
      kubectl get pods -n kube-system >&2 || true
      exit 1
    fi
    sleep 3
    waited=$((waited + 3))
  done

  echo "Waiting for Traefik ingress controller to become available..."
  kubectl rollout status deployment/traefik -n kube-system --timeout=120s

  echo ""
  echo "Cluster 'k3d-${CLUSTER_NAME}' is ready:"
  kubectl get nodes
  kubectl get pods -n kube-system
}

main "$@"

