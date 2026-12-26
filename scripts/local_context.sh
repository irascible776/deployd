#!/usr/bin/env bash
# Shared by the local lifecycle commands. Never use the operator's active context.
set -euo pipefail
umask 077
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export GHOSTSHIP_CLUSTER_NAME="${GHOSTSHIP_CLUSTER_NAME:-deployd-local}"
export GHOSTSHIP_HTTP_PORT="${GHOSTSHIP_HTTP_PORT:-8081}"
export GHOSTSHIP_HTTPS_PORT="${GHOSTSHIP_HTTPS_PORT:-8444}"
cluster="$GHOSTSHIP_CLUSTER_NAME"
[[ "$cluster" =~ ^deployd-[a-z0-9][a-z0-9-]*$ ]] || { echo "Use a dedicated deployd-* cluster." >&2; exit 1; }
for port in "$GHOSTSHIP_HTTP_PORT" "$GHOSTSHIP_HTTPS_PORT"; do
  [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] && (( port <= 65535 )) || { echo "Invalid port." >&2; exit 1; }
done
state="$ROOT/.local/$cluster"
namespace=gs-platform
dashboard="http://deployd.localtest.me:$GHOSTSHIP_HTTP_PORT"
api="http://api.ghostship.localtest.me:$GHOSTSHIP_HTTP_PORT"
export KUBECONFIG
KUBECONFIG="$(mktemp)"
trap 'unlink "$KUBECONFIG"' EXIT

use_cluster() {
  k3d kubeconfig get "$cluster" > "$KUBECONFIG"
  [[ "$(kubectl config current-context)" == "k3d-$cluster" ]] || exit 1
}

require_managed_cluster() {
  local actual
  actual="$(docker inspect -f '{{.Id}}' "k3d-$cluster-server-0")"
  [[ -f "$state/node" && "$actual" == "$(cat "$state/node")" ]] || {
    echo "Unrecognized cluster. Refusing to manage it." >&2
    exit 1
  }
}
