# M11 — Testing, Benchmarks, Evidence & Resume Proof

## Goal
Run the full acceptance matrix, collect **real reproducible measurements** (`k6`, Prometheus, DB evidence, failure injection logs), and replace every placeholder target (`70%`, `<30s`, `60%`) in your README and CV with **honest, measured numbers**.

> **Rule:** Never invent, estimate, or round up a metric. If a target misses (e.g., rollback took `38s` instead of `<30s`), report the actual number and explain why — interviewers respect honest engineering analysis far more than fake perfection!

## Benchmark Suite (from `TESTING_BENCHMARKS.md`)

Store each dated run inside `docs/benchmarks/<YYYY-MM-DD>_<name>/` with raw output, exact commit SHA, machine specs, and reproduction command.

| Benchmark | What to measure | Key caveat to keep honest |
|---|---|---|
| **B01 — Manual vs. Automated** | Hands-on operator seconds (5–10 trials) for manual build+apply vs. GhostShip push→live | Separate hands-on time from total CI elapsed time |
| **B02 — Rollout & Rollback (`k6`)** | Availability %, P95 latency, errors, failure-detection → rollback-decision → verified restored `v1` | Distinguish *decision→restored* vs. *total incident time*; cached vs. uncached image pull |
| **B03 — Ghost Mode RAM & Wake (`k6`)** | Steady idle app-pod working set (MiB & %) before vs. after scale-to-zero; cold-start time; **100-req burst** → verify `1` logical wake job | Separate app-only RAM from platform + wake-gateway RAM; **no EC2 bill claim** |
| **B04 — Concurrency & Ordering** | 1 vs. multiple workers, duplicate webhooks, same-env competing deploys, stale late builds | Record queue wait P50/P95, jobs/sec, retries, and DB contention |
| **B05 — Crash Recovery & Drift** | `SIGKILL` before/after K8s apply, stale lease completion rejection, manual drift repair | Verify actual HTTP endpoint matches expected version after recovery |
| **B06 — Previews & HPA** | Preview create/cleanup latency, close-during-build non-resurrection, HPA scale-up/down + P95 | Run HPA separately from Ghost Mode |

## Security & Final Checklist
- [ ] Run full Pytest unit + integration suite against real Postgres + `k3d`.
- [ ] Verify `T36` security boundaries: owner isolation, invalid HMAC rejected, fork PR rejected, preview secrets separated from prod, non-root containers, no host mounts/Docker socket, redacted logs/API responses, scoped deletion only.
- [ ] Confirm root `README.md` traces one complete end-to-end example and includes quickstart, architecture diagram, limitations (single-node SPOF, trusted workloads), and feature status table.
- [ ] Confirm every maintained folder has a short `readme_<foldername>.md`.
- [ ] Map each resume bullet and interview concept to its exact file, function, test, and benchmark folder.

## Writing Verified Resume Bullets
Only after passing verification, replace *"targeting..."* with **measured** outcomes:
- *"Built GhostShip, a self-hosted Kubernetes deployment platform using FastAPI, PostgreSQL, Docker, and GitHub Actions with concurrent workers and lease-based recovery, cutting hands-on deployment time by **[measured %]** across **[N]** trials."*
- *"Implemented readiness-gated rolling updates, verified automatic rollbacks, and desired-state reconciliation (plus drift detection) restoring healthy releases in **[measured s]** median under `k6` load; automated AWS EC2 provisioning with Terraform and Helm *(include only if cloud run verified)*."*
- *"Integrated Prometheus/Grafana observability, CPU-based HPA, and opt-in hibernation with PostgreSQL single-flight wake-up (1 wake job per 100 concurrent requests), reducing idle app memory by **[measured % / MiB]**."*

