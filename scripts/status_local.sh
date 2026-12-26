#!/usr/bin/env bash
source "$(dirname "$0")/local_context.sh"
require_managed_cluster
k3d cluster list "$cluster"
use_cluster
kubectl get deployment,statefulset,pvc,job,ingress -n "$namespace"
kubectl get deployment -n observability
echo "Dashboard $dashboard"
for url in "$api/readyz" "$dashboard/healthz"; do
  curl --max-time 5 -fsS -o /dev/null -w '%{url_effective} %{http_code}\n' "$url"
done
