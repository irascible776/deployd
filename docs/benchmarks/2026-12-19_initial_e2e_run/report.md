# Initial Verified Test & Benchmark Evidence (19 December 2026)

- **Environment:** Local laptop — Linux Mint 22.3, 4 CPU cores, 7.7 GiB RAM (~2.5 GiB free with `k3d` + `ghostship-postgres` running), 23 GiB free disk
- **Versions:** Docker `29.1.3`, `k3d v5.9.0` (`k3s v1.35.5+k3s1`), `kubectl v1.38.0`, `helm v4.3.3`, PostgreSQL `16.16`, Python `3.12.3`, Node `v24.24.0`, Next.js `15.5.31`
- **Test image:** `ghostship-demo-http@sha256:7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6` (non-root `uid=10001`, pre-cached in `k3d` containerd)

## Verified Test Counts (run via Gemini Hydrogen Low test subagent)

| Suite | Result |
|---|---|
| `examples/demo_http/test_demo_http.py` | **5 passed, 0 failed** (`1.831s`) |
| `backend/tests/test_unit_core.py` (pure + mocked `wake_gateway` httpx) | **8 passed, 0 failed** |
| `backend/tests/test_integration_postgres.py` (real PG16; mocked GitHub API) | **6 passed, 0 failed** |
| `backend/tests/test_integration_k3d_e2e.py` (real PG16 + real `k3d` + Traefik) | **1 passed, 0 failed** (`65.81s`) |
| `frontend/` (`tsc --noEmit && next build`) | **Passed** (0 errors) |
| `infra/helm/ghostship` (`helm lint && helm template`) | **Passed** (0 chart failures, 11 K8s objects rendered) |

## Measured Values (Honest Scope & Caveats)

- **`MEASURED_BROKEN_V3_DETECT_PLUS_ROLLBACK_SECONDS=23.6`**
  - **Scope:** Local `k3d` with pre-cached `ghostship-demo-http` image, `rollout_timeout_seconds=15`, `rollout_poll_interval_seconds=1.0`, `APP_VERSION=v3` with `FAIL_READY=true` rolling over healthy `v2`.
  - **Includes:** Detection timeout (`15s`) + rollback re-apply + verified `/version == "v2"` through Traefik.
  - **Caveat:** Cold GHCR image pulls, slow startup probes, or longer production `rollout_timeout_seconds` (`90s`) will take longer. Not a cloud or uncached benchmark.
- **Ghost Mode single-flight (PG16):** 100 concurrent calls (`max_workers=20`) to `request_single_flight_environment_wake()` against a `sleeping` row produced **1** `wake_initiated` result and **1** `wake` job row in PostgreSQL.

## Bugs Caught & Fixed During Real Testing
1. **Stale SQLAlchemy identity-map after raw SQL `UPDATE`** (`job_queue.py`): Fixed by adding `execution_options(populate_existing=True)` in `claim_next_queued_deployment_job()` and `sweep_expired_job_leases()`.
2. **Local `k3d image import` tag-only indexing:** Registered immutable `@sha256` reference in `k3d-ghostship-server-0` containerd (`ctr -n k8s.io images tag ...`).
3. **Classic Kubernetes `RollingUpdate` false-positive verifier bug** (`kubernetes_client.py`, `deployment_worker.py`, `state_reconciler.py`): During `maxUnavailable=0, maxSurge=1`, `updated_replicas=1`, `ready_replicas=1`, and `available_replicas=1` were all true while the *new* broken `v3` pod failed `/readyz`. Fixed by requiring `total_replicas == updated_replicas and unavailable_replicas == 0` (matching `kubectl rollout status`).

## Still Pending Before Resume Claims Change
- `k6` availability/load tests (`B01` manual vs. automated, `B02` rolling availability under continuous load, `B03` steady idle RAM working set before/after scale-to-zero, `B06` live CPU HPA scale-up/down).
- Installing `kube-prometheus-stack` in `k3d` (values/dashboard JSON ready) and running a live GitHub repo push webhook/callback test.
- AWS EC2 Terraform apply & smoke test (templates ready — requires account/credit check & explicit approval).

