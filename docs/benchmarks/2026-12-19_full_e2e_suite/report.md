# GhostShip — Full Live E2E & `k6` DevOps Benchmark Report (19 December 2026)

- **Environment:** Local laptop — Linux Mint 22.3, 4 CPU cores, 7.7 GiB RAM, 22 GiB free disk
- **Stack versions:** Docker `29.1.3`, `k3d v5.9.0` (`k3s v1.35.5+k3s1`), `kubectl v1.38.0`, `helm v4.3.3`, `k6 v2.4.0`, `Terraform v1.17.3`, PostgreSQL `16.16`, Python `3.12.3`, Node `v24.24.0`, Next.js `15.5.31`
- **Image digest:** `ghostship-demo-http@sha256:7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6` (non-root `uid=10001`, pre-cached in `k3d` containerd)
- **Raw outputs:** [metrics.json](metrics.json), [b02_k6_summary.json](b02_k6_summary.json), [b02_k6_stdout.txt](b02_k6_stdout.txt), [b03_k6_summary.json](b03_k6_summary.json), [b03_k6_stdout.txt](b03_k6_stdout.txt), [b06_k6_summary.json](b06_k6_summary.json), [b06_k6_stdout.txt](b06_k6_stdout.txt)

---

## Live Measured Results

### B04 — PostgreSQL `FOR UPDATE SKIP LOCKED` Queue Claim Throughput
| Concurrent Workers | Jobs | Duplicate Claims | Elapsed (s) | Claims/sec | Speedup vs 1 |
|---|---|---|---|---|---|
| 1 | 100 | **0** | `1.661s` | **`60.2`** | `1.00×` |
| 2 | 100 | **0** | `0.660s` | **`151.4`** | `2.51×` |
| 4 | 100 | **0** | `0.536s` | **`186.5`** | `3.10×` |

- Also measured **2 real independent `python -m app.worker` OS processes** deploying 2 separate apps on `k3d` concurrently after a real `SIGKILL` crash recovery: **`11.14s`**.

### B02 — Continuous `k6` Availability During Rolling Update & Broken Rollback
- Load: `480` total requests at `10 req/s` over `48s` through Traefik on `k3d-ghostship`.
- `v1` cold local deploy: **`7.42s`**
- `v2` healthy rolling update: **`7.27s`**
- Broken `v3` (`FAIL_READY=true`, `rollout_timeout_seconds=15`) detect + auto-rollback to verified `v2`: **`24.07s`** total (~`9.07s` from rollback decision to restored healthy `v2`).
- **Response breakdown:** `v1 = 103`, `v2 = 354`, **broken `v3 = 0`**, non-200 timeouts = `23` (during the old `v1` pod `SIGTERM` / Traefik endpoint drain window).
- **Measured availability:** **`457 / 480 = 95.21%`** (not assumed zero downtime — honest measurement!).
- **Latency:** P50 **`5.17 ms`**, P90 **`9.17 ms`**, P95 **`11.89 ms`**.

### B03 — Live Ghost Mode (`Traefik → gs-platform/gs-wake-* → wake-gateway → ghostship-api → PG16`)
- App Pod working set before sleep (`kubectl top`): **`12 MiB`** (`demo_http`) → **`0 Pods` / `0 MiB`** while sleeping (**`100%` of app Pod working set reclaimed**).
- Platform/gateway overhead (measured separately): `wake-gateway` **`37 MiB`**, `ghostship-api` **`107 MiB`**.
  - *Honest trade-off:* Ghost Mode saves substantial RAM when hibernating multiple heavier apps (`128–512 MiB` each); for a single `12 MiB` fixture, platform overhead dominates, and it does **not** reduce a fixed EC2 VM's bill while the VM stays running.
- **100-VU concurrent `k6` burst against sleeping app:** **`100 / 100` returned `503` + `Retry-After`**, `0` timeouts / `0` crashes, and PostgreSQL created **EXACTLY `1` logical wake job**.
- Burst latency: P50 **`4.12 s`**, P95 **`4.99 s`** (on single-replica `ghostship-api` on 4-core laptop).
- **Cold-start wake-to-ready time:** **`6.83 s`** (verified `/version == "v1"`).

### B06 — Live CPU HPA Scaling Under Staged `k6` Load
- Config: `minReplicas = 1`, `maxReplicas = 3`, `targetCPU = 40%`, `cpu_request = 50m`, hitting `/cpu?ms=180`.
- Load: **`1,790` requests at `21.04 req/s` — `0.00%` HTTP failure rate (`1,790 / 1,790` `200 OK`)**.
- Latency: P50 **`299.13 ms`**, P95 **`497.44 ms`**, max **`709.16 ms`**.
- **Scaling verified:** HPA scaled live **`1 → 3` replicas** (peak `501%` avg utilization → `266%` as load eased).
- **Reconciler safety:** `reconciler_fought_hpa_replicas = false`.

---

## Real Production-Class Bugs Caught & Fixed During Testing
1. **Stale SQLAlchemy identity-map after raw SQL `UPDATE`** (`job_queue.py`) → fixed with `execution_options(populate_existing=True)`.
2. **Offline `k3d image import` tag-only indexing** → registered immutable `@sha256` digest ref in `k3d` containerd.
3. **Kubernetes `RollingUpdate` false-positive verifier bug** (`deployment_worker.py`, `state_reconciler.py`) → required `total_replicas == updated_replicas and unavailable_replicas == 0`.
4. **Terminating-pod `ResourceQuota` hold** → added `terminationGracePeriodSeconds: 10` on stateless HTTP workloads.
5. **Cross-namespace Kubernetes `Ingress` limitation** (`manifest_builder.py`, `deployment_worker.py`) → placed Ghost Mode `gs-wake-<env_id>` Ingress objects inside `gs-platform` pointing directly to `Service/wake-gateway`.
6. **Kubernetes `enableServiceLinks` env-var collision** (`Service/wake-gateway` injected `WAKE_GATEWAY_PORT=tcp://...`, crashing Pydantic `int` parsing) → set `enableServiceLinks: false` in Helm + Pod templates.
7. **`ndots:5` + ISP DNS wildcard hijack** (`ghostship-api.gs-platform.svc.cluster.local` resolved to `185.38.109.201` via `.domain.name`!) → added trailing root dot (`.`) to all internal Kubernetes FQDNs.
8. **100-VU connection-pool starvation** in Ghost Mode 2-hop `resolve → wake` flow → collapsed into single-hop atomic `POST /internal/routes/check-or-wake` + sized SQLAlchemy pool to `20+30`.

---

## Honest Still-Pending Items
- **B01 manual hands-on baseline:** Needs human stopwatch trials comparing manual build+apply vs. GhostShip push→live (not fabricated).
- **Prometheus/Grafana cluster install:** `kube-prometheus-stack` values (`infra/observability/prometheus_values.yaml`) and Grafana dashboard JSON are ready; live `/metrics` verified from `ghostship-api`.
- **Live AWS EC2 run (`M7`):** `terraform validate` passed (`v1.17.3`), Helm lint/template passed (`v4.3.3`) — **`terraform apply` intentionally NOT run** pending credit check & explicit owner approval.
- **Live GitHub repository push test:** Option A workflow/callback/stale-build/PR-tombstone verified against real PostgreSQL with a labeled fake GitHub API adapter.

