#!/usr/bin/env bash
# Import one archive at a time so containerd resolves each tag independently.
source "$(dirname "$0")/local_context.sh"
require_managed_cluster
(( $# > 0 )) || { echo "Provide localhost/name:tag images." >&2; exit 1; }
node="k3d-$cluster-server-0"
for image in "$@"; do
  [[ "$image" =~ ^localhost/[a-z0-9._/-]+:[a-zA-Z0-9._-]+$ ]] || {
    echo "Use an explicit localhost/name:tag." >&2
    exit 1
  }
  docker save "$image" | docker exec -i "$node" ctr -n k8s.io images import --digests - >/dev/null
  digest="$(docker exec "$node" ctr -n k8s.io images ls | awk -v tag="$image" '$1 == tag {print $3}')"
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "Missing manifest digest." >&2; exit 1; }
  ref="${image%:*}@$digest"
  docker exec "$node" ctr -n k8s.io images tag --force "$image" "$ref" >/dev/null
  echo "$ref"
done
