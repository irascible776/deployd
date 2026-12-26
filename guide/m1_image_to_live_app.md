# M1 — Vertical Slice: Image Digest to Live URL

## Goal
Build the smallest **real end-to-end deployment**: submit an approved container image digest to FastAPI → store Project, Environment, Revision, Deployment, and Job in PostgreSQL → return `202 Accepted` → Python worker claims the job and creates K8s `Namespace`, `Deployment`, `Service`, and `Ingress` → visit the live URL and see the version response.

## Concepts You'll Learn
- Asynchronous `202 Accepted` API design
- SQLAlchemy + Alembic migrations & atomic transactions
- Typed Kubernetes Python client (no `kubectl` shelling out)
- Kubernetes `Deployment`, `ClusterIP Service`, `Ingress`, probes, and immutable `@sha256` image references
- Deterministic resource naming & ownership labels

## Suggested Files (readable `snake_case`)
```text
backend/app/
  config.py                     # Centralized tunable defaults
  main.py                       # FastAPI entrypoint
  worker.py                     # Standalone worker entrypoint
  db/
    database.py                 # Engine + session helper
    models.py                   # Initial tables
  projects/
    project_service.py          # Create/list projects & envs
  deployments/
    deployment_service.py       # Atomic enqueue of revision + deployment + job
  jobs/
    job_queue.py                # Minimal claim/complete/fail helpers
  orchestrator/
    kubernetes_client.py        # Thin wrapper around K8s Python SDK
    manifest_builder.py         # Pure functions building K8s specs + ownership labels
    deployment_worker.py        # Top-to-bottom deploy execution flow
```

## Step-by-Step Checklist

### 1. Run PostgreSQL locally for development
Use a dedicated local Postgres container or a `StatefulSet`/`Deployment` with a PVC in the `gs-platform` namespace. Verify connection via `DATABASE_URL` in `.env` (gitignored, plus commit `.env.example`).

### 2. Create initial schema & Alembic migration
Tables needed for `M1` (keep clean so `M2–M5` extend them easily):
- `users` (seed 1 local operator for now)
- `projects` (`owner_id`, `slug`, `repo_full_name`, `default_port`, `ready_path`)
- `environments` (`project_id`, `kind`, `external_key`, `namespace`, `desired_state`, `desired_generation`, `active_revision_id`, `observed_status`)
- `revisions` (`environment_id`, `image_ref`, `config_snapshot`, `verified_at`)
- `deployments` (`environment_id`, `revision_id`, `generation`, `status`, `error_reason`)
- `jobs` (`environment_id`, `deployment_id`, `job_type`, `state`, `attempt`, `max_attempts`, `lease_owner`, `lease_until`, `lease_epoch`, `idempotency_key`)
- `deployment_events` (`deployment_id`, `environment_id`, `seq`, `event_type`, `detail`, `created_at`)

### 3. Build pure `manifest_builder.py` (easy to unit test!)
- Deterministic names from validated slugs/IDs (e.g., namespace `gs-p1-prod`, deployment `app`, service `app`, ingress `app`).
- Ownership labels on **every** object:
  - `app.kubernetes.io/managed-by: ghostship`
  - `ghostship.io/project-id`, `ghostship.io/environment-id`, `ghostship.io/generation`
- Security defaults: `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `automountServiceAccountToken: false`, dropped Linux capabilities.
- Reject non-digest image refs (must include `@sha256:`), invalid ports, or empty readiness path.

### 4. Import or push demo image & wire API
- For local `M1`, import `examples/demo_http:v1` into `k3d` (or push to GHCR public repo) and note its exact `@sha256:...` digest.
- Build endpoints:
  - `POST /api/v1/projects`
  - `POST /api/v1/environments/{id}/deploy` (validates input, writes `revision + deployment + job` in **one transaction**, returns `202` with IDs)
  - `GET /api/v1/environments/{id}`
  - `GET /api/v1/deployments/{id}`
  - `GET /healthz` and `GET /readyz`

### 5. Build minimal `deployment_worker.py`
Read cleanly from top to bottom:
1. Claim next queued job from Postgres (`commit` immediately — never hold DB tx open!).
2. Build owned K8s manifests via `manifest_builder.py`.
3. Create/update `Namespace`, `Deployment`, `Service`, `Ingress` via `kubernetes_client.py`.
4. Poll rollout status & ready endpoints up to `rollout_timeout_seconds`.
5. Update deployment (`active` or `failed`) + append `deployment_events`.

### 6. Implement minimal Stop / Delete
Ensure delete checks GhostShip ownership labels before deleting the environment namespace — never delete an unlabeled namespace!

## Debugging Tips
- **ImagePullBackOff on `k3d`:** `k3d image import <image> -c ghostship` and make sure `imagePullPolicy: IfNotPresent` for imported local test images (or pull real GHCR digest).
- **Pod stuck unready:** `kubectl describe pod -n gs-p1-prod` + `kubectl logs -n gs-p1-prod <pod>`.
- **Ingress 404:** check `Host` header matches `Ingress.spec.rules[0].host` and Traefik pod is running in `kube-system`.

## Acceptance Gate
- [ ] Clean DB migrates up with Alembic from scratch.
- [ ] `POST /deploy` returns `202` fast and survives an API restart before the worker runs.
- [ ] Worker deploys `demo_http` by `@sha256` digest; `curl -H "Host: <app-host>" http://localhost:<port>/version` returns `v1`.
- [ ] Invalid image/port is rejected (`400`/`422`) with zero K8s objects created.
- [ ] Delete removes only the GhostShip-owned environment namespace.
- [ ] Unit tests cover `manifest_builder.py` and input validation.


## Local installation and networking

Run ./scripts/start_local.sh and use the printed dashboard URL. Verify ./scripts/status_local.sh before submitting an image digest. For private communication follow [the dashboard guide](m4_dashboard_auth_and_live_logs.md#connecting-two-applications). See the [installation results](../docs/phase1_live_test_report.md) and [network tests](../docs/phase2_live_test_report.md).
