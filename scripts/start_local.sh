#!/usr/bin/env bash
source "$(dirname "$0")/local_context.sh"
for tool in docker k3d kubectl helm curl python3; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done
docker info >/dev/null
node="k3d-$cluster-server-0"
mkdir -p "$state"
if docker inspect "$node" >/dev/null 2>&1; then
  if [[ -f "$state/install_pending" && ! -e "$state/node" ]]; then
    marker="$(docker inspect -f '{{index .Config.Labels "deployd.install"}}' "$node")"
    [[ -n "$marker" && "$marker" == "$(cat "$state/install_pending")" ]] || {
      echo "Interrupted installation marker does not match this node." >&2
      exit 1
    }
    docker inspect -f '{{.Id}}' "$node" > "$state/node"
    unlink "$state/install_pending"
  fi
  require_managed_cluster
  if [[ "$(docker inspect -f '{{.State.Running}}' "$node")" != true ]]; then
    k3d cluster start "$cluster"
  fi
else
  [[ ! -e "$state/node" ]] || { echo "Cluster missing. Restore into a fresh cluster." >&2; exit 1; }
  python3 -c 'import uuid; print(uuid.uuid4())' > "$state/install_pending"
  k3d cluster create "$cluster" --servers 1 --agents 0 --wait --timeout 240s \
    --runtime-label "deployd.install=$(cat "$state/install_pending")@server:0" \
    --kubeconfig-update-default=false --kubeconfig-switch-context=false \
    -p "127.0.0.1:$GHOSTSHIP_HTTP_PORT:80@loadbalancer" \
    -p "127.0.0.1:$GHOSTSHIP_HTTPS_PORT:443@loadbalancer"
  docker inspect -f '{{.Id}}' "$node" > "$state/node"
  unlink "$state/install_pending"
fi
use_cluster
kubectl --request-timeout=5s get --raw=/readyz >/dev/null 2>&1 || {
  echo "Waiting for the Kubernetes API"
  for attempt in {1..60}; do
    if kubectl --request-timeout=5s get --raw=/readyz >/dev/null 2>&1; then
      break
    fi
    if (( attempt == 60 )); then
      echo "Kubernetes API did not become ready" >&2
      exit 1
    fi
    sleep 2
  done
}
kubectl wait --for=create "node/$node" --timeout=180s
kubectl wait --for=condition=Ready "node/$node" --timeout=180s
kubectl wait -n kube-system --for=create deployment/traefik --timeout=180s
kubectl rollout status -n kube-system deployment/traefik --timeout=180s

build_image() {
  local name="$1" folder="$2" id tag
  shift 2
  id="$(docker build -q "$@" "$ROOT/$folder")" || return 1
  tag="$name:${id#sha256:}"
  docker tag "$id" "$tag" || return 1
  echo "$tag"
}
backend="$(build_image ghostship-backend backend)"
gateway="$(build_image ghostship-wake-gateway wake_gateway)"
ui="$(build_image deployd-dashboard frontend --build-arg NEXT_PUBLIC_HTTP_PORT="$GHOSTSHIP_HTTP_PORT" \
  --build-arg NEXT_PUBLIC_GRAFANA_URL="http://grafana.localtest.me:$GHOSTSHIP_HTTP_PORT")"
images="$(docker exec "$node" ctr -n k8s.io images ls -q)"
for image in "$backend" "$gateway" "$ui"; do
  if ! grep -Fxq "docker.io/library/$image" <<< "$images"; then
    docker save "$backend" "$gateway" "$ui" | docker exec -i "$node" ctr -n k8s.io images import - >/dev/null
    break
  fi
done

kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f -
mode=new
if [[ -n "$(kubectl -n "$namespace" get pvc/data-platform-db-0 secret/ghostship-secrets --ignore-not-found -o name)" ]]; then
  mode=existing
fi
python3 "$ROOT/scripts/local_platform_secret.py" "$state/platform_keys.json" "$GHOSTSHIP_HTTP_PORT" "$mode" |
  kubectl apply --server-side -f -
helm upgrade --install platform-db "$ROOT/infra/helm/platform_db" -n "$namespace" --wait --timeout 5m

if [[ -f "$state/restore.dump" ]]; then
  kubectl exec -i -n "$namespace" platform-db-0 -- pg_restore -U ghostship -d ghostship \
    --single-transaction --exit-on-error --no-owner --no-acl < "$state/restore.dump"
  rm "$state/restore.dump"
fi

helm upgrade --install ghostship "$ROOT/infra/helm/ghostship" -n "$namespace" --wait --timeout 5m \
  --set config.environment=local --set migrate=true --set worker.replicas=1 \
  --set ingress.host=api.ghostship.localtest.me --set dashboard.enabled=true --set-string dashboard.image="$ui" \
  --set config.prometheusBaseUrl=http://prometheus.observability.svc.cluster.local.:9090 \
  --set image.repository=ghostship-backend --set-string image.tag="${backend##*:}" \
  --set wakeGateway.image.repository=ghostship-wake-gateway --set-string wakeGateway.image.tag="${gateway##*:}"

monitoring="$ROOT/infra/observability"
kubectl create namespace observability --dry-run=client -o yaml | kubectl apply -f -
kubectl create configmap ghostship-dashboard-json -n observability \
  --from-file="$monitoring/ghostship_dashboard.json" --dry-run=client -o yaml | kubectl apply -f -
if [[ ! -s "$state/grafana_password" ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' > "$state/grafana_password"
fi
kubectl create secret generic grafana-admin -n observability \
  --from-file=password="$state/grafana_password" --dry-run=client -o yaml | kubectl apply --server-side -f -
kubectl apply -f "$monitoring/live_stack.yaml"
kubectl rollout status deployment -n observability --timeout=180s
for url in "$api/readyz" "$dashboard/healthz" "$dashboard/"; do
  curl --retry 12 --retry-all-errors --retry-delay 2 --max-time 5 -fsS "$url" >/dev/null
done
echo "Dashboard $dashboard"
echo "Grafana http://grafana.localtest.me:$GHOSTSHIP_HTTP_PORT"
echo "Operator credentials are in $state/platform_keys.json. Keep this file private."
