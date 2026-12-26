# deployd

`deployd` (formerly *GhostShip*) is a personal, self-hosted Kubernetes deployment control plane for trusted, Dockerfile-based stateless HTTP applications. It automates the journey from a GitHub commit or immutable container image digest (`@sha256:...`) to a healthy Kubernetes-backed URL with release history, rollback, reconciliation, observability, PR previews, Ghost Mode hibernation, and CPU-based autoscaling.

> **Engineering focus:** GitHub Actions handles **CI** (tests, Docker build, push to GHCR). `deployd`'s modular **FastAPI** control plane + independent **Python worker processes** handle **CD** (durable Postgres queue, per-env lease locking, generation fencing, admission checks, rollout verification, rollback, drift detection, reconciliation, and single-flight wake-up). Kubernetes (`K3s` / `k3d`) handles Pod scheduling, `containerd` runtime, probes, and rolling replacement.

---

## End-to-End Walkthrough (One Full Request Lifecycle)

Trace what happens when you push commit `abc123` to `main` on a registered repository:

1. **GitHub Webhook (`push`):**
   - `POST /integrations/github/webhook` → [webhook_handler.py](backend/app/integrations/github/webhook_handler.py) verifies `X-Hub-Signature-256` against the **raw** body, deduplicates `X-GitHub-Delivery` in `webhook_events`, sets `environments.desired_sha = abc123`, and bumps `desired_generation` (e.g., `4 → 5`).
2. **CI Build (GitHub Actions → GHCR):**
   - [ghostship.yml](examples/github_workflow/ghostship.yml) runs tests, builds the Dockerfile, pushes to GHCR, captures the immutable `@sha256:<64-hex>` digest, and calls `POST /integrations/github/build-result` from the dependent `notify_ghostship` job.
3. **Authoritative Verification & Atomic Enqueue:**
   - [build_callback_handler.py](backend/app/integrations/github/build_callback_handler.py) verifies the callback token, allowlisted workflow/prefix, and **terminal `completed/success`** run via [github_api_client.py](backend/app/integrations/github/github_api_client.py).
   - If a newer push already advanced `desired_sha`, the build is recorded as `superseded`. Otherwise [deployment_service.py](backend/app/deployments/deployment_service.py) checks cluster capacity ([capacity_admission.py](backend/app/resources/capacity_admission.py)) and atomically writes `Revision + Deployment (queued) + Job (queued)` in **one PostgreSQL transaction**, returning `202 Accepted`.
4. **Worker Claim & Per-Environment Serialization:**
   - An independent worker process ([worker.py](backend/app/worker.py)) claims the job with `SELECT ... FOR UPDATE SKIP LOCKED` ([job_queue.py](backend/app/jobs/job_queue.py)), acquires the environment's lease row with a monotonically increasing `fence_epoch` ([environment_lock.py](backend/app/jobs/environment_lock.py)), and starts a lease heartbeat thread.
5. **Manifest Apply & Rollout Verification:**
   - [deployment_worker.py](backend/app/orchestrator/deployment_worker.py) checks `generation` and `tombstone`, builds deterministic owned manifests ([manifest_builder.py](backend/app/orchestrator/manifest_builder.py)) with non-root security defaults, applies them via the typed Kubernetes SDK ([kubernetes_client.py](backend/app/orchestrator/kubernetes_client.py)) with **no open DB transaction**, and watches `observedGeneration`, image digest, ready replicas, and Service endpoints.
6. **Commit, Automatic Rollback, or Crash Recovery:**
   - **Healthy:** marks revision `known_good`, updates `deployments.status = active`, records `deployment_events`, and finalizes the job conditionally on `(worker_id, lease_epoch)`.
   - **Unhealthy:** transitions `failed → rolling_back`, re-applies the prior `known_good` revision, verifies recovery (`rolled_back` or `rollback_failed`). First-ever deploy failure stays `failed`.
   - **Worker Crash:** `lease_sweeper` requeues expired leases; [state_reconciler.py](backend/app/reconciliation/state_reconciler.py) observes matching healthy K8s state and finalizes DB cleanly without duplicate deploys.
7. **Live UI & Traffic:**
   - Visitors hit `http://<slug>.localtest.me:8080` → **Traefik** → **K8s Service** → ready **Pod** (or through [wake_gateway/main.py](wake_gateway/main.py) when Ghost Mode is enabled).
   - The Next.js dashboard ([frontend/](frontend/readme_frontend.md)) displays status, drift alerts, retained revisions, real Prometheus metrics (or `Unavailable`), durable SSE deployment events (`Last-Event-ID`), and bounded live Pod logs.

---

## Repository Map

- [AGENTS.md](AGENTS.md) — Locked architecture, engineering invariants, and Ecotone-inspired coding conventions
- [DEVOPS_LEARNING_GUIDE.md](DEVOPS_LEARNING_GUIDE.md) — Video & official-doc study guide for Docker, K8s, Helm, Traefik/DNS/TLS, GitHub Actions, Prometheus/Grafana, Terraform & AWS
- [guide/](guide/readme_guide.md) — Step-by-step milestone build guides (`M0`–`M11`)
- [docs/decisions/](docs/decisions/readme_decisions.md) — Accepted ADRs (`001`–`005`)
- [docs/runbooks/](docs/runbooks/readme_runbooks.md) — Concise incident runbooks
- [backend/](backend/readme_backend.md) — FastAPI control plane, Python worker, reconciler, migrations, and Pytest suite
- [frontend/](frontend/readme_frontend.md) — Next.js + TypeScript + Tailwind CSS dashboard
- [wake_gateway/](wake_gateway/readme_wake_gateway.md) — Standalone Ghost Mode reverse proxy (F5)
- [examples/](examples/readme_examples.md) — `demo_http` non-root fixture & GitHub Actions workflow template
- [infra/](infra/readme_infra.md) — Local `k3d` scripts, Helm chart, observability config, and AWS Terraform templates *(templates only — never auto-applied)*

---

## Local platform installation

Phase 1 implementation is pending live validation. See the [completion plan](deployd_completion_plan.md) and [prerequisites, credentials and restore procedure](scripts/readme_scripts.md).

```bash
./scripts/start_local.sh
```

The dedicated deployd-local cluster serves the [dashboard](http://deployd.localtest.me:8081) through Traefik. PostgreSQL uses a local persistent claim. The previous ghostship installation stays separate. Use the lifecycle scripts for status, stop and backup.

## Known Limitations & Trust Boundaries

- **Trusted workloads only:** Plain containers share the host kernel; untrusted/public multi-tenant hosting would require microVMs (Firecracker/gVisor) and isolated build sandboxes.
- **Single-node SPOF:** Local `k3d` and single-EC2 K3s share one failure domain. Pod restarts and rolling updates work, but node loss requires restore from backup or future multi-node HA.
- **No exactly-once side effects across DB and Kubernetes:** Designed for at-least-once attempts, deterministic owned resources, `generation` + `lease_epoch` fencing, read-after-write observation, and reconciliation.
- **Ephemeral Pod logs:** Deployment events are durable in PostgreSQL; Pod logs vanish on deletion unless Loki is added.
- **Ghost Mode vs. cost:** Scaling idle Pods to zero frees host CPU/RAM capacity; it does not reduce a fixed EC2 instance's bill while the VM keeps running.
- **Kubernetes Secrets:** Values are Fernet-encrypted in PostgreSQL, but K8s `Secret` objects are base64-encoded unless cluster etcd encryption is configured.
- **Cloud provisioning:** AWS Terraform templates live in [infra/terraform/](infra/terraform/readme_terraform.md) and are **never** applied without verifying credits/region and explicit owner approval.


### Local startup and secret import

With [local prerequisites](scripts/readme_scripts.md) installed, run
`./scripts/start_local.sh`. Open the dashboard, create a project using the
trusted image repository and set the app port and probe paths. Open the project
card and select **Env vars → Import .env**. On Linux, press Ctrl+H in the file
chooser to show hidden files if needed. Selecting the file sends it to the
local API for a preview. Review the production project and the new and replaced
keys, then confirm. Every imported value becomes a secret. Unlisted keys remain
unchanged. Use literal values because references do not expand. Import is disabled
for PR previews. Deploy the immutable image digest from Overview to apply changes.

### Networking between deployed apps

Use [Networking](guide/m4_dashboard_auth_and_live_logs.md#connecting-two-applications) on the receiving app to grant a production caller access. The internal URL is for application servers in the same cluster. Browsers use the public URL. See [the live networking report](docs/phase2_live_test_report.md).

### Changing configuration

See [runtime variables and public build settings](guide/m4_dashboard_auth_and_live_logs.md#changing-application-configuration). Runtime changes need a new deployment. Public frontend arguments need a new image. Keep secrets out of Docker build contexts, build arguments and browser bundles.

### Dashboard and monitoring checks

The [dashboard acceptance report](docs/phase5_live_test_report.md) covers Chrome and the Kubernetes installation. The [monitoring report](docs/phase6_monitoring.md) includes SSE reconnects, controlled request counts, Grafana provisioning and the limits of pod log retention. See [remaining live checks](docs/remaining_live_checks.md) for the scope of local registry and preview tests.
