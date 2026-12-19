#!/usr/bin/env bash
set -euo pipefail

# Verifies whether the active k3d/K3s CNI actually enforces Kubernetes NetworkPolicy
# by creating two throwaway namespaces, applying default-deny ingress in namespace A,
# and testing HTTP connectivity from namespace B. Always cleans up on exit.

SUFFIX="$(date +%s)"
NS_TARGET="gs-netpol-test-target-${SUFFIX}"
NS_CLIENT="gs-netpol-test-client-${SUFFIX}"
EXPECTED_CONTEXT="${GHOSTSHIP_KUBE_CONTEXT:-k3d-ghostship}"

cleanup() {
  kubectl delete namespace "$NS_TARGET" "$NS_CLIENT" --ignore-not-found --wait=false >/dev/null 2>&1 || true
}
trap cleanup EXIT

if ! command -v kubectl >/dev/null 2>&1; then
  echo "ERROR: 'kubectl' is not installed on PATH." >&2
  exit 1
fi

CURRENT_CONTEXT="$(kubectl config current-context 2>/dev/null || true)"
if [[ "$CURRENT_CONTEXT" != "$EXPECTED_CONTEXT" ]]; then
  echo "ERROR: Active context is '${CURRENT_CONTEXT}', expected '${EXPECTED_CONTEXT}'." >&2
  echo "Set GHOSTSHIP_KUBE_CONTEXT or switch contexts before running this check." >&2
  exit 1
fi

echo "Creating throwaway namespaces '$NS_TARGET' and '$NS_CLIENT'..."
kubectl create namespace "$NS_TARGET"
kubectl create namespace "$NS_CLIENT"

kubectl apply -n "$NS_TARGET" -f - <<'EOF'
apiVersion: apps/v1
kind: Deployment
metadata:
  name: target-http
spec:
  replicas: 1
  selector:
    matchLabels:
      app: target-http
  template:
    metadata:
      labels:
        app: target-http
    spec:
      containers:
        - name: python-http
          image: python:3.12-alpine
          command: ["python3", "-m", "http.server", "8000"]
          ports:
            - containerPort: 8000
---
apiVersion: v1
kind: Service
metadata:
  name: target-http
spec:
  selector:
    app: target-http
  ports:
    - port: 8000
      targetPort: 8000
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: deny-all-ingress
spec:
  podSelector: {}
  policyTypes:
    - Ingress
EOF

kubectl rollout status deployment/target-http -n "$NS_TARGET" --timeout=120s

echo "Probing blocked cross-namespace connection (expecting timeout/failure)..."
if kubectl run netpol-probe --rm -i --restart=Never -n "$NS_CLIENT" \
  --image=python:3.12-alpine --timeout=30s -- \
  python3 -c "import urllib.request; urllib.request.urlopen('http://target-http.${NS_TARGET}.svc.cluster.local:8000', timeout=3)" \
  >/dev/null 2>&1; then
  echo "WARNING: Cross-namespace request SUCCEEDED despite deny-all NetworkPolicy!" >&2
  echo "Your cluster CNI is not enforcing NetworkPolicy. Record this gap before M8." >&2
  exit 1
fi

echo "PASS: Cross-namespace ingress was blocked by NetworkPolicy."

