# GhostShip Live Full-Stack E2E & Observability Report

**Date:** 2026-12-19  
**Environment:** Local `k3d-ghostship` (`k3s v1.35.5+k3s1`, 4 vCPU, 7.7 GiB RAM host)  
**Raw JSON:** [metrics.json](metrics.json)  
**Runner Script:** [run_live_full_stack_e2e.py](../../../scripts/run_live_full_stack_e2e.py)  
**Image Ref (pre-cached locally):** `ghostship-demo-http@sha256:7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6`

## 1. Live Stack Deployed

Applied [live_stack.yaml](../../../infra/observability/live_stack.yaml) (`observability` namespace) and [platform_live.yaml](../../../infra/local/platform_live.yaml) (`gs-platform` namespace), plus `ghostship-api` port-forwarded to `127.0.0.1:8000` and Next.js `15.5.31` production server (`npm start`) on `http://127.0.0.1:3000`.

| Namespace | Pod | Live CPU | Live RAM |
|---|---|---:|---:|
| `gs-platform` | `ghostship-api` | `8m` | `129Mi` |
| `gs-platform` | `ghostship-worker` | `16m` | `103Mi` |
| `gs-platform` | `wake-gateway` | `8m` | `43Mi` |
| `observability` | `prometheus` (`v3.2.1`) | `7m` | `41Mi` |
| `observability` | `kube-state-metrics` (`v2.14.0`) | `2m` | `13Mi` |
| `observability` | `grafana` (`11.5.2`) | `32m` | `123Mi` |
| `gs-live-demo-11e2762b-prod` | `app-67d9c98b5b-cj42w` | `2m` | `12Mi` |

Host memory available after full stack rollout + live traffic: **`2.5Gi`** / `7.7Gi`.

## 2. Prometheus Scrape Targets (5 / 5 `up`)

| Job | Health | Scrape URL | Error |
|---|---|---|---|
| `ghostship-api` | `up` | `http://ghostship-api.gs-platform.svc.cluster.local.:8000/metrics` | none |
| `ghostship-worker` | `up` | `http://ghostship-worker.gs-platform.svc.cluster.local.:9108/metrics` | none |
| `kube-state-metrics` | `up` | `http://kube-state-metrics.observability.svc.cluster.local.:8080/metrics` | none |
| `kubernetes-cadvisor` | `up` | `https://kubernetes.default.svc.cluster.local.:443/api/v1/nodes/k3d-ghostship-server-0/proxy/metrics/cadvisor` | none |
| `traefik` | `up` | `http://10.42.0.8:9100/metrics` | none |

## 3. End-to-End Live Journey Results (`live-demo`)

- **Auth via Next.js proxy (`:3000/api/v1/auth/login` → `ghostship-api`):** `ok` (`operator@localhost`)
- **Secret masking (`LIVE_API_KEY`):** passed — masked (`••••`) in `/variables`; canary string absent from `/variables`, `/events`, and `/logs`.
- **`v1` deploy (in-cluster `ghostship-worker`):** `active` in **`5.55s`**
- **`v1` traffic batch (`60` `/version` + `40` `/cpu?ms=35`):** `100/100` HTTP `200` (`v1: 100`), P50 `7.40ms`, P95 `42.79ms`
- **`v2` rolling update (in-cluster `ghostship-worker`):** `active` in **`6.27s`**
  - Continuous live probe during rollout: `45` HTTP `200` (`v1: 44`, `v2: 1`), `1` HTTP `502`, `1` client error (Traefik `code="499"`) → **`95.74%`** availability. This honestly surfaces the Kubernetes/Traefik `preStop` endpoint-removal race during pod termination.
- **`v2` traffic batch (`60` `/version` + `40` `/cpu?ms=35`):** `100/100` HTTP `200` (`v2: 100`), P50 `7.64ms`, P95 `43.60ms`
- **Persisted `v2` lifecycle events:** `4` (`deployment_queued`, `deploy_apply_started`, `rollout_verifying`, `deployment_active`)
- **Live Kubernetes pod logs:** `30` lines fetched from `app-67d9c98b5b-cj42w`, secret absent
- **Jobs API:** `2` recent jobs recorded for `live-demo`

## 4. Live Metrics Returned by `/api/v1/environments/{id}/metrics`

Backed by live in-cluster `prometheus.observability.svc.cluster.local.:9090`:

| Field | Measured Value |
|---|---|
| `status` | `"ok"` |
| `namespace` | `gs-live-demo-11e2762b-prod` |
| `cpu_millicores` | `26.0` |
| `memory_mib` | `16.88` |
| `requests_per_second` | `2.633` |
| `http_5xx_ratio` | `0.0` (single `502` counter increment yielded `rate[2m]=0`; raw `traefik_requests_total` shows `200: 245`, `502: 1`, `499: 1`) |
| `pod_restarts` | `0` |

## 5. Next.js SSR Routes & Grafana Dashboard Verification

- **Next.js routes (`http://127.0.0.1:3000`):** `/` (`200`), `/jobs` (`200`), `/environments/11e2762b-cbad-45b4-a205-188f1680bb2c` (`200`).
- **Grafana `11.5.2` (`grafana.localtest.me:8080`):** Prometheus datasource auto-provisioned (`200`); dashboard `GhostShip Platform & Workloads` auto-loaded at `/d/bg7r4bf034dfke/ghostship-platform-and-workloads`.
- **All 8 Grafana panel queries executed via Grafana's Prometheus datasource proxy (all HTTP `200`):**
  - `Queued Jobs`: `0` series (no jobs currently queued)
  - `Running Jobs`: `1` series → `0`
  - `Deploy Duration P95 (s)`: `1` series → `9.75` (`outcome="active"`, histogram bucket interpolation over `5.55s` and `6.27s`)
  - `Rollbacks & Reconcile Mismatches`: `0` series (clean run, no rollback or drift occurred)
  - `Workload CPU Usage (cores)`: `1` series → `0.0272` (`gs-live-demo-11e2762b-prod`)
  - `Workload Memory Working Set (MiB)`: `1` series → `16.88` (`gs-live-demo-11e2762b-prod`)
  - `Traefik RPS & 5xx Ratio`: `5` RPS series + `2` `5xx` series
  - `Ghost Mode Wake Duration P95 (s)`: `1` series → `NaN` (`live-demo` stayed in `manual` mode; Ghost Mode burst benchmark is recorded separately in [2026-12-19_full_e2e_suite/report.md](../2026-12-19_full_e2e_suite/report.md))

## 6. What Was Not Verified Visually / Pending

- **Browser screenshots:** Not captured because Chrome remote debugging (`127.0.0.1:9222` / `DevToolsActivePort`) was not running when the browser agent attempted to attach.
- **Still pending from overall project roadmap:** `B01` human manual stopwatch baseline, live GitHub repo CI push (verified with fake GitHub API), and authorized AWS EC2 `terraform apply` (templates validated only).

