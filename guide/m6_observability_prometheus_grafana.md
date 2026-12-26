# M6 — Observability: Prometheus, Grafana & Runbooks

## Goal
Add real operational visibility across GhostShip, Kubernetes, and Traefik so you can **spot a bad deploy, diagnose why it failed, and verify recovery** using metrics + logs + dashboards.

## Concepts You'll Learn
- Prometheus pull/scrape model, counters, gauges, histograms & PromQL (`rate`, `histogram_quantile`)
- Label cardinality discipline (why commit SHAs / request IDs must **never** be metric labels!)
- Scraping platform metrics, `kube-state-metrics`/cAdvisor, and Traefik HTTP metrics
- Building useful Grafana dashboards & concise incident runbooks

## Suggested Modules & Files
```text
backend/app/monitoring/
  metrics_registry.py           # prometheus-client counters/gauges/histograms
  prometheus_client.py          # Bounded query helper for dashboard summary cards
infra/observability/
  live_stack.yaml               # Lightweight standalone k3d manifest (Prometheus + KSM + Grafana)
  prometheus_values.yaml        # Memory-capped Helm config for kube-prometheus-stack / EC2
  ghostship_dashboard.json      # Exported Grafana dashboard JSON
docs/runbooks/
  unhealthy_deployment.md
  stuck_job_lease.md
  image_pull_backoff.md
  db_outage.md
```

## Step-by-Step Checklist

### 1. Instrument GhostShip API & Worker (`/metrics`)
Expose safe, low-cardinality metrics via `prometheus-client`:
- `ghostship_jobs_queued` (gauge, by `job_type`)
- `ghostship_jobs_running` (gauge)
- `ghostship_job_retries_total` (counter, by `job_type`, `reason`)
- `ghostship_job_dead_letter_total` (counter)
- `ghostship_deploy_duration_seconds` (histogram, by `outcome`)
- `ghostship_rollbacks_total` (counter, by `trigger`: `auto` | `manual`, `outcome`)
- `ghostship_reconcile_mismatches_total` (counter, by `kind`)
- `ghostship_wake_duration_seconds` (histogram — populated starting `M9`)

### 2. Install Prometheus + Grafana in `observability` namespace
Use Helm (`kube-prometheus-stack` with **trimmed values** so it fits comfortably on a laptop/8 GB VM — disable unused heavy components and set retention like `7d` + CPU/RAM limits).
- Configure ServiceMonitor / scrape jobs for:
  - GhostShip API & worker `/metrics`
  - Traefik HTTP metrics (RPS, 5xx ratio, request duration histogram)
  - `kube-state-metrics` + kubelet/cAdvisor (Pod restarts, CPU/RAM working set, desired vs. ready replicas)

### 3. Build one crisp Grafana dashboard (`ghostship_dashboard.json`)
Focus on signals that actually matter during an incident:
1. **App traffic:** RPS, HTTP 5xx error rate, P95 latency (via `histogram_quantile` — never average percentiles!)
2. **App health:** CPU usage vs. limit, RAM working set vs. limit, Pod restarts, ready vs. desired replicas
3. **GhostShip control plane:** queue depth, active jobs, deploy duration P50/P95, rollout outcomes, rollbacks, reconcile mismatches

### 4. Wire summary metrics into Next.js UI
Query Prometheus through `prometheus_client.py` (with short timeout) so the UI displays real CPU/RAM/RPS or honestly displays `Unavailable` when Prometheus is down.

### 5. Write practical runbooks (`docs/runbooks/`)
Keep each runbook 1 page max: **Symptom → What to check (exact commands/panels) → Common cause → Safe fix → How to verify recovery**.

## Debugging Tips
- **High RAM usage in `k3d`:** lower Prometheus retention, scrape interval (`30s` locally is fine), and disable Alertmanager/node-exporter extras if unused.
- **Empty Traefik metrics:** check K3s Traefik flags/Service exposes metrics port (usually `9100`).
- **Missing `container_memory_working_set_bytes` labels:** check cAdvisor label names (`namespace`, `pod`, `container`).

## Acceptance Gate
- [x] Real CPU, RAM, RPS, HTTP 5xx series, Pod restarts, running jobs, and deploy duration appear in Prometheus & Grafana (`docs/benchmarks/2026-12-19_live_full_stack/`).
- [x] No high-cardinality labels (commit SHA, request ID, URL query string) in `/metrics`.
- [x] Dashboard/API honestly returns `unavailable` when Prometheus is unreachable (`prometheus_client.py`).
- [x] Controlled fault & rollback verification recorded in `docs/benchmarks/2026-12-19_full_e2e_suite/`; browser visual screenshots still pending Chrome remote debugging.
- [x] `M0–M6` local core MVP live stack is verified!


## Local dashboard and application logs

Open an environment and choose Logs. Application shows a selected pod or the first available pod. Previous crash reads the previous container instance in that pod. Deployment shows persisted release events. Build links to the matching GitHub Actions run. Search and severity filters apply to the visible buffer. Pause closes the stream. Resume can miss entries that have already left the Kubernetes tail. Copy and download include only the filtered buffer, capped at 1,000 lines.

For live checks use the dashboard ingress on port 8081. Traefik sends /api/v1 directly to FastAPI. Kubernetes timestamps distinguish repeated messages with different times. The server resumes after the last matching event ID. If the cursor falls outside the available window the server sends a gap event and the available tail. Pod logs are ephemeral.

See [monitoring results](../docs/phase6_monitoring.md) before interpreting a missing series as zero.
