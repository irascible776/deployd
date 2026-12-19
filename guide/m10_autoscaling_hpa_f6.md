# M10 — Horizontal Pod Autoscaling (F6)

## Goal
Let operators enable **CPU-based Kubernetes HPA** (`min_replicas`, `max_replicas`, `target_cpu_percent`) on eligible stateless apps, verify scale-up/scale-down under `k6` load, and ensure GhostShip's reconciler never fights HPA over `replicas`.

## Concepts You'll Learn
- Kubernetes `HorizontalPodAutoscaler` (`autoscaling/v2`) & `metrics-server`
- Why CPU **requests** are mandatory for percentage-based HPA
- Controller ownership boundaries (HPA owns `replicas`; GhostShip owns image/limits/env)
- Scale-up responsiveness vs. scale-down stabilization window (preventing thrashing)

## Step-by-Step Checklist

### 1. Confirm `metrics-server` works
K3s / `k3d` normally ships `metrics-server` by default. Verify:
```bash
kubectl get deployment metrics-server -n kube-system
kubectl top nodes
kubectl top pods -A
```

### 2. Enforce scaling policy rules
In `projects`/`environments` config validation:
- `scaling_mode` enum: `'fixed'` | `'hibernate'` | `'hpa'`
- Reject setting both `hibernate` (Ghost Mode) and `hpa` on the same environment!
- Require explicit `cpu_request` (e.g., `100m`) whenever `scaling_mode == 'hpa'`.
- Enforce sane bounds inside cluster capacity (`min >= 1`, `max <= configured_cap`).

### 3. Build HPA manifest & wire into worker/reconciler
- Add `build_hpa_manifest()` in `manifest_builder.py` (with GhostShip ownership labels + `minReplicas`, `maxReplicas`, CPU `averageUtilization`).
- In `manifest_builder.py`, **omit** `spec.replicas` on Deployments managed by HPA so updates/reconciles don't reset scaled replicas back to 1!
- In `drift_detector.py`, skip `replicas` drift checks when `scaling_mode == 'hpa'`.
- When explicitly stopping an HPA-enabled app: remove/disable the HPA **first**, then scale to `0`.

### 4. Test under staged CPU load (`k6`)
Use the `CPU_BURN_MS` endpoint on `examples/demo_http`:
1. Start with low steady load (verify stays at `minReplicas = 1`).
2. Ramp up CPU load → watch `kubectl get hpa -w` and `kubectl get pods` scale up toward `maxReplicas`.
3. Drop load → observe scale-down after stabilization window (default ~5 min in K8s unless tuned).
4. Record replica counts, CPU %, throughput, and P95 latency in Grafana / `k6`.

## Debugging Tips
- **HPA shows `<unknown>/50%`:** almost always missing `resources.requests.cpu` on the container or `metrics-server` not ready.
- **Replicas keep snapping back to `1`:** your worker or reconciler is still writing `spec.replicas` on an HPA-managed Deployment!

## Acceptance Gate
- [ ] `kubectl top pods` reports live metrics.
- [ ] Enabling HPA + Ghost Mode together is rejected with a clear error.
- [ ] Staged `k6` CPU load scales Pods up and back down within configured bounds.
- [ ] Running reconciliation during an active scale-up does **not** reset replica count.
- [ ] Explicitly stopping an HPA app removes the HPA cleanly before scaling to `0`.

