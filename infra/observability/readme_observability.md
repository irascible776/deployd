# observability

Holds lightweight Prometheus/Grafana configs tuned for a 7.7 GiB dev laptop or small EC2 node, plus the exported GhostShip Grafana dashboard JSON (M6).

- **Start reading:** [live_stack.yaml](live_stack.yaml) (standalone local `k3d` manifests: Prometheus `v3.2.1` + `kube-state-metrics` + Grafana `11.5.2`), [prometheus_values.yaml](prometheus_values.yaml) (Helm values for `kube-prometheus-stack`), then [ghostship_dashboard.json](ghostship_dashboard.json).
- **Depends on:** `kubectl` (for `live_stack.yaml`) or `helm` + `prometheus-community/kube-prometheus-stack` (for `prometheus_values.yaml`).


The standalone dashboard is recreated from JSON by `scripts/start_local.sh`. Live Phase 6 findings are in [phase6_monitoring.md](../../docs/phase6_monitoring.md).
