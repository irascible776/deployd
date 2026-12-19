#!/usr/bin/env bash
set -euo pipefail

CLUSTER_NAME="${GHOSTSHIP_CLUSTER_NAME:-ghostship}"

if ! command -v k3d >/dev/null 2>&1; then
  echo "ERROR: 'k3d' is not installed on PATH." >&2
  exit 1
fi

if ! k3d cluster list 2>/dev/null | awk '{print $1}' | grep -qx "$CLUSTER_NAME"; then
  echo "Cluster '$CLUSTER_NAME' does not exist. Nothing to delete."
  exit 0
fi

echo "Deleting k3d cluster '$CLUSTER_NAME'..."
k3d cluster delete "$CLUSTER_NAME"
echo "Deleted cluster '$CLUSTER_NAME'."

