# deployd completion roadmap

Scope: a self-hosted platform for one operator and trusted, Dockerfile-based stateless HTTP applications. Keep a modular FastAPI backend and independent Python workers from the same image. Run Next.js, PostgreSQL, workers, wake gateway and monitoring on one K3s server (k3d locally). Kubernetes schedules workloads. GitHub Actions owns CI and GHCR builds. deployd owns CD. A single node is a failure domain.

This roadmap supplements [M0–M11](guide/readme_guide.md) and the [live Xindia findings](docs/xindia_live_test_report.md). Existing implementations need verification. Checkboxes represent acceptance, not code availability. P0 blocks dependable operation. P1 is required for the portfolio release. Estimates are focused days, roughly 27–45 total.

For each phase review existing behavior, implement gaps, run unit and real integration tests, capture relevant Chrome desktop/mobile evidence, fix failures and repeat. Record changed files, commands, results, remaining risks and decisions. Update README, matching guide and ADRs when decisions change. See [Phase 1 acceptance](docs/phase1_live_test_report.md) and [Phase 2 networking](docs/phase2_live_test_report.md).

## 1. Platform installation and containerization · P0 · 2–3 days

- [x] Package standalone Next.js in a non-root multi-stage image with health checks, limits, Helm Deployment, Service and Traefik ingress. Keep API, workers and gateway independent. Replace terminal-bound startup.
- [x] Install internal PostgreSQL StatefulSet, PVC, Secret, readiness and ordered Alembic Job. Preserve the old Docker database and encryption keys until migration and restoration are verified. Consolidate platform manifests in Helm.
- [x] Provide install, start, stop, status, backup, restore and explicit disposable reset scripts. Start must work with no cluster and return after readiness.
- [x] Use a separate fresh cluster. Test missing prerequisites, invalid configuration, first start, repeated start without duplicates, terminal closure, dashboard/API pod replacement, database pod replacement and cluster stop/start. Restore a database copy in isolation. Verify project counts, history and decryption without printing values.
- [x] In real Chrome log in, inspect API requests, create a fixture project, import a dummy secret, refresh and repeat after restarts. Capture screenshots, errors and HTTP results. Confirm no host Next.js process is required.

## 2. Networking · P0 · 2–3 days

- [x] Route dashboard and /api/v1 directly through Traefik on one origin. Expose stable public and generated internal URLs. Add owned, explicit application links to settings, manifests and reconciliation. Preserve default isolation.
- [x] Differentiate DNS, timeout, refusal, TLS, policy and port failures. Diagnose Atlas and Redis separately.
- [x] Test localhost browser and public ingress, permitted and denied private callers, link persistence after redeploy, preview isolation and external HTTPS, DNS, database and cache connectivity. Verify Xindia without policy patches.

## 3. Configuration and secrets · P0 · 1–2 days

- [x] Extend masked file import with paste/drop, conflict counts, duplicate and line errors, empty values, confirmation and pending changes. Support search, edit, delete and bulk replace.
- [x] Separate public build arguments from runtime configuration and encrypted secrets. Explain rebuild versus redeploy. Edit paths, ports, timeouts, resources, image source, branch and dependencies.
- [x] Exercise original Xindia files, malformed input and replacements. Verify encrypted storage, redaction in responses, logs and image layers, mounted changes after redeploy, public variable rebuild and preview isolation.

See [Phase 3 evidence](docs/phase3_live_test_report.md) and [runtime results](docs/phase3_runtime_tests.md). Local preview secret isolation passed. Hosted PR events remain open. See [live fixtures](docs/remaining_live_checks.md).

## 4. GitHub to live URL · P0 · 3–5 days

- [ ] Configure trusted repository, branch, nested root, Dockerfile and build context, automatic and manual releases. Provide templates and a reliable local multi-image import path.
- [ ] Show tests → build → GHCR digest → verified callback → queue → rollout → live URL. Verify terminal successful workflow, repository, path, ref, commit and desired generation.
- [ ] Test first push, second push, broken Dockerfile, failed build preserving active release, duplicate, late and invalid callbacks, private pulls, multiple local imports and configuration-only release. No manual cluster commands on normal push.

See [Phase 4 live results and open items](docs/phase4_progress.md).

## 5. Dashboard · P1 · 3–5 days

- [x] Dashboard shows project status, usage, available capacity, recent deployments and primary create action. Navigation covers projects, deployments, monitoring and settings.
- [x] Separate Overview, Deployments, Logs, Environment, Networking and Settings. Move scaling to settings. Replace “bento”, raw generation codes and ambiguous resource abbreviations. Preserve form values during submission. Explain failures with endpoint, timeout, next action and expandable details.
- [ ] Chrome at 360, 390, 768, 1366 and 1920 px. Test keyboard, refresh, login/logout, empty/loading/error states, creation, import, deploy, history, rollback confirmation, resource edits, pause, resume, restart and removal.

See [dashboard acceptance](docs/phase5_live_test_report.md).

## 6. Logs and monitoring · P0 · 2–3 days

- [ ] Verify direct SSE, fix bounded tail cursor, reconnect and deduplicate. Provide pod selector, search, severity, pause, copy, bounded download, previous crash and separate build, app and deployment streams.
- [x] Provision Grafana views for platform, Kubernetes, releases, applications and queue. Show CPU, memory, capacity, traffic, errors, latency, restarts, replicas, deployment duration and worker health. Distinguish zero from missing data.
- [x] Generate over 150 lines, reconnect, restart pods and Grafana, compare known traffic and 500s with Prometheus, stop and restore worker. Verify live frames in Chrome.

See [live log and monitoring evidence](docs/phase6_monitoring.md). Build logs open in GitHub Actions.

## 7. Release reliability · P0 · 2–3 days

- [x] Centralize tunable startup, liveness, readiness and rollout budgets. Account for surge, terminating and failed pods, HPA bounds and platform reserves. Explain pull, probe, quota, port, configuration, crash and OOM errors.
- [x] Preserve immutable snapshots, commit, time and configuration differences. Clearly mark current and verified rollback choices.
- [x] Run healthy V1 → V2 under k6, then crash, failed readiness, slow startup and memory pressure fixtures. Verify returned content, automatic and manual rollback, failed first deploy and rollback_failed. Measure failed requests.

[Live evidence and limitations](docs/phase7_evidence/readme_phase7_evidence.md)

## 8. Recovery and drift · P1 · 2–3 days

- [x] Review queue heartbeat, leases, epochs, retry limits, dead letters, ownership and repair controls. Display desired state, last observation and drift.
- [x] Race two workers, submit duplicates, expire a lease, kill workers before and after apply, restart API and DB, interrupt Kubernetes access. Verify no stale finalization or false success. Delete pods and managed Services, change owned image and unrelated fields. Repair only owned fields when enabled.

[Phase 8 recovery results](docs/phase8_evidence/readme_phase8_evidence.md)

## 9. HPA, Ghost Mode and previews · Deferred

Deferred from the current DevOps demo scope. The following checks remain optional follow-up work.

[Demo readiness walkthrough](docs/demo_readiness/readme_demo_readiness.md)

- [ ] Exercise CPU load and cooldown under k6. Measure response and enforce replica bounds. Reconciliation must respect HPA.
- [ ] Sleep after 60 demo seconds. Fire 100 simultaneous requests and verify one logical wake job and readiness. No silent replay of writes, no resurrection of stopped or deleted apps, no simultaneous HPA and sleep.
- [ ] Create, update and close trusted preview PRs, enforce caps, verify no production secrets or changes. Close during build and confirm late callback cannot recreate resources.

## 10. Security and recovery · P0 · 2–4 days

[Local rehearsal completed](docs/phase10_evidence/readme_phase10_evidence.md). Off-machine backups deferred. Full cluster restore and live monitoring hardening remain open.

- [ ] Review operator credentials, HTTPS cookies, request protection, ownership, RBAC, monitoring access, callbacks and redaction. Verify non-root hosted workloads, resource bounds, no host mounts, privilege, Docker socket or unnecessary API tokens.
- [ ] Schedule encrypted off-machine backups with retention and separate master-key protection. Restore on an isolated fresh installation. Verify account, project history, secret decryption, release references, networking and application recovery. Measure restoration time.

## 11. Cloud · P1 · 2–4 days

- [ ] Compare actual free capacity and expiry. Prepare Terraform network, VM, restricted SSH, firewall, storage, bootstrap, Helm and optional ARM64 images. Validate locally. Obtain explicit approval before provisioning or consuming credits.
- [ ] Configure production secrets, wildcard DNS, TLS renewal and backups. Test another network, mobile access, GitHub callback, private links, VM restart, dashboard outage and cleanup. Document single-node limits.

## 12. Final evidence · P1 · 3–5 days

- [ ] Maintain HTML, multipage Next.js, API, linked pair, slow, broken, CPU, memory and logging fixtures. Run Pytest, real PostgreSQL/k3d, Playwright, HTTP, k6, Prometheus, Helm and Terraform checks.
- [ ] Repeat Xindia in three stages after baseline fixtures. Use isolated seeded local dependencies, then verified external integrations and authorized workflows, then updates, failure, rollback and restarts. No manual infrastructure patches.
- [ ] Record full Chrome journey from login through repository, import, deployment, logs, live page, push, rollback, scaling, wake, Grafana, deletion and cleanup.
- [ ] Save raw results, exact SHA, timestamps, resource budgets, fixture versions, methodology and limitations. Targets only: small ready-image deployment under 30s, zero failed requests under defined healthy rollout load, ≥70% lower idle fixture resources, one wake job, no duplicate claims or observed secret leakage, recovery and preview cleanup within configured budgets.
- [ ] Publish walkthrough, architecture, sequence, DB and networking diagrams, setup, security, incident and restore runbooks, benchmarks, screenshots and demo instructions.

## Scope boundary

No public registration, subscriptions, teams, arbitrary untrusted workloads, managed database marketplace, custom scheduler/runtime, service mesh, multi-region or automatic VM scaling. Optional multi-node k3d demonstration after acceptance. Release requires all gates and honest recording of any external blockers.
