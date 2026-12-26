#!/usr/bin/env bash
source "$(dirname "$0")/local_context.sh"
require_managed_cluster
[[ "${1:-}" == "--delete-$cluster" ]] || {
  echo "Deletes the entire disposable cluster including its volumes. Back up first."
  echo "Confirm with --delete-$cluster"
  exit 1
}
k3d cluster delete "$cluster"
mv "$state" "$(mktemp -d "$ROOT/.local/retired.XXXXXXXX")/"
