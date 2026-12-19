# GhostShip | Phase-by-Phase Build Guides

This folder contains a plain-English, step-by-step engineering guide for **every milestone** of GhostShip (`M0` through `M11`). Each guide tells you:
- **Goal & why it matters** (both SDE and DevOps concepts learned)
- **Exact files/components to build** (following our `AGENTS.md` naming style)
- **Step-by-step checklist**
- **Common failure modes & how to debug them**
- **Acceptance gate** (what must pass before moving to the next phase)

> **Rule:** Never jump to a later phase until the current phase's acceptance gate is actually tested and passing on your machine.

---

## Milestone Roadmap & Status

| Guide | Phase | Status | Key Outcome |
|---|---|---|---|
| [m0_setup_and_decisions.md](m0_setup_and_decisions.md) | M0 — Setup & Locked Decisions | Done | Tools installed (`docker`, `k3d`, `kubectl`, `helm`, `k6`, `terraform`), `NetworkPolicy` & `demo_http` verified |
| [m1_image_to_live_app.md](m1_image_to_live_app.md) | M1 — Image Digest to Live URL | Done | FastAPI + PG16 + Alembic (13 tables) + worker deploying `demo_http@sha256:...` via Traefik verified |
| [m2_durable_releases_and_f1_f3.md](m2_durable_releases_and_f1_f3.md) | M2 — Durable Queue, Admission & Rollback (F1–F3) | Done | `SKIP LOCKED` (`186.5/s` @ 4w), env lease epochs, `LimitRange`, `k6` rollout/rollback (`95.21%` avail, `0` `v3` leaks, `24.07s` detect+rollback) |
| [m3_github_ci_and_ordering.md](m3_github_ci_and_ordering.md) | M3 — GitHub CI/CD & Stale-Build Fencing | Verified (Fake GH API) | HMAC, dedupe, Option A callback, stale-build superseding & CI builds UI verified; live GitHub repo push optional |
| [m4_dashboard_auth_and_live_logs.md](m4_dashboard_auth_and_live_logs.md) | M4 — Dashboard, Auth & Live Logs (F7) | Done | Auth cookie, Fernet secrets (masked on read), `/jobs` dead-letter UI, policy editor, SSE resume & Pod logs verified; Next.js build passes |
| [m5_reconciliation_and_drift_f4.md](m5_reconciliation_and_drift_f4.md) | M5 — Reconciliation & Drift Detection (F4 + F8) | Done | Real `SIGKILL` recovery, crash-after-apply recovery, drift auto-repair, K8s outage stale marker verified on `k3d` |
| [m6_observability_prometheus_grafana.md](m6_observability_prometheus_grafana.md) | M6 — Prometheus, Grafana & Runbooks | Done & Live Verified | `5/5` Prometheus targets `up`, live API/UI `/metrics`, Grafana dashboard queries verified (`docs/benchmarks/2026-12-19_live_full_stack/`) |
| [m7_aws_terraform_and_helm.md](m7_aws_terraform_and_helm.md) | M7 — AWS, Terraform & Helm (Cloud Demo) | Validated (No Apply) | `helm lint` + `helm template` passed (11 objects); `terraform validate` passed (`v1.17.3`, **never applied**) |
| [m8_pr_previews.md](m8_pr_previews.md) | M8 — PR Preview Environments | Done (Fake GH API) | Distinct preview URLs, zero prod secrets in K8s `Secret`, cap=2 & closure tombstone verified on real PG16 + `k3d` |
| [m9_ghost_mode_f5.md](m9_ghost_mode_f5.md) | M9 — Ghost Mode: Hibernation & Single-Flight (F5) | Done & Benchmarked | Live `wake-gateway` in `k3d`: `100` concurrent `k6` VUs → `1` wake job (`100×` `503 Retry-After`), `6.83s` wake, `12→0 MiB` app RAM |
| [m10_autoscaling_hpa_f6.md](m10_autoscaling_hpa_f6.md) | M10 — Horizontal Pod Autoscaling (F6) | Done & Benchmarked | Live `k6` CPU load (`1,790` reqs, `0%` errors) scaled HPA `1 → 3` replicas; reconciler ignored `replicas` |
| [m11_testing_benchmarks_and_cv.md](m11_testing_benchmarks_and_cv.md) | M11 — Benchmarks, Failure Matrix & CV Proof | Done (Local Suite) | `B02/B03/B04/B06` + live full-stack E2E saved in `docs/benchmarks/`; browser screenshots & `B01` stopwatch pending |

---

## Core MVP vs. Extensions
- **Local Core MVP:** `M0` → `M6` (zero cloud cost, complete SDE + DevOps engine).
- **Cloud Demo:** `M7` (conditional on AWS credits/budget + explicit owner go-ahead).
- **Differentiators:** `M8` → `M10` (PR previews, Ghost Mode, HPA).
- **Proof & Polish:** `M11` (replace placeholder targets with real measured numbers).

See also: [../AGENTS.md](../AGENTS.md) (workspace rules) and [../DEVOPS_LEARNING_GUIDE.md](../DEVOPS_LEARNING_GUIDE.md) (learning videos & docs).

