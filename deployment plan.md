# deployd Deployment Plan

> **Strategy:** Verify everything locally first, run a **temporary** AWS EC2 K3s demo only when needed, and tear it down immediately afterward with `terraform destroy` so nothing runs continuously or racks up surprise bills.

---

## Current Architecture

`deployd` (formerly *GhostShip*) needs a real Kubernetes API (`K3s` / `k3d`) to manage apps, so it cannot run solely on static/serverless hosting. The platform consists of:

1. **PostgreSQL 16** — state, release history, encrypted secrets, events, and durable job queue
2. **FastAPI control plane** (`backend/`) — REST API, auth, webhooks, metrics, SSE streams
3. **Python worker(s)** (`python -m app.worker`) — applies Kubernetes manifests, verifies rollouts, handles rollbacks, drift detection, reconciliation
4. **Next.js dashboard** (`frontend/`) — Lagoon Bento UI (proxies `/api/v1/*` to the API)
5. **Optional `wake_gateway/`** — Ghost Mode scale-to-zero reverse proxy
6. **Observability** — Prometheus + `kube-state-metrics` + Grafana

---

## Phase 1 — Local Verification (`k3d`, \$0)

1. Start the full local stack with one command:
   ```bash
   ./scripts/start_local.sh
   ```
   This starts/creates `k3d-ghostship`, starts `ghostship-postgres` (port `5433`, attached to Docker network `k3d-ghostship`), runs `alembic upgrade head`, imports local `ghostship-*` images if `gs-platform` pods report pull errors, waits for `/readyz`, and starts the Next.js UI.
2. Open the two human-facing URLs:
   - **Deploy UI:** `http://localhost:3000` (local dev login: `user` / `pass1234` — **never** reuse on a public host)
   - **Admin Analytics (Grafana):** `http://grafana.localtest.me:8080` (local dev login in `infra/observability/live_stack.yaml` — override in cloud)
3. Complete end-to-end testing (automated + browser UI checks on desktop and ~360px mobile):
   - Backend unit & integration tests (`backend/.venv/bin/pytest`)
   - Sign in, invalid-password rejection, unauthenticated `401`
   - Bento grid (`live-demo` featured card with real 30-minute Prometheus memory curve, gradients, borderless rounded tiles)
   - Clicking project name/URL opens the deployed app in a new tab (`http://live-demo.localtest.me:8080`); `Copy` copies the URL
   - `Pause` / `Resume` and `Remove` confirmation modal (test destructive actions only on a throwaway project)
   - `+ Deploy new project` modal (3 required fields + collapsed *Advanced settings*)
   - Detail tabs: `Overview` (real memory curve, honest `Unavailable` metrics), `Logs` (`App logs` + `Previous crash` toggle + durable `Deploy events`), `Env vars` (Edit/Replace only — no delete route), `Deploys` (rollback, recent deploys, scaling/resources, collapsed `Internal info`)
   - `Queue` page (`/jobs`) and Grafana dashboard/Prometheus datasource
4. Fix any bugs found and re-verify before moving to cloud.
5. Stop local services when done to free RAM:
   ```bash
   k3d cluster stop ghostship
   docker stop ghostship-postgres
   ```

---

## Phase 2 — Prepare the Repo for Cloud (Still \$0)

Resolve these gaps before provisioning any AWS resources:

1. **Build and push real images to GHCR:**
   - Build and push `backend/` and `wake_gateway/` images to GitHub Container Registry (`ghcr.io/<owner>/...`).
   - Replace the placeholder `ghcr.io/example/...` image paths in `infra/helm/ghostship/values.yaml`.
2. **Add PostgreSQL and migrations to the cluster setup:**
   - The current Helm chart (`infra/helm/ghostship/`) packages `api`, `worker`, and `wake_gateway` only.
   - Add a PostgreSQL manifest/PVC (or external DB) plus an `alembic upgrade head` migration Job/step.
3. **Decide where to host `frontend/`:**
   - **Option A (lowest VM RAM, free):** Deploy `frontend/` on Vercel with `GHOSTSHIP_API_ORIGIN` pointing at the AWS API URL.
   - **Option B (single-VM self-hosted):** Add a `frontend/Dockerfile` plus Kubernetes Deployment/Service/Ingress inside the Helm chart.
4. **Prepare strong production secrets:**
   - Never use local defaults (`user` / `pass1234`, `local-dev-*`, `ghostship_local`) on a public VM.
   - Store real generated values in an out-of-band Kubernetes `Secret` named `ghostship-secrets`:
     - `DATABASE_URL`
     - `OPERATOR_EMAIL`
     - `OPERATOR_PASSWORD`
     - `SESSION_SIGNING_KEY`
     - `SECRETS_MASTER_KEY`
     - `INTERNAL_API_TOKEN`
     - GitHub integration secrets (`GITHUB_WEBHOOK_SECRET`, `GITHUB_CALLBACK_SECRET`, `GITHUB_API_TOKEN`) if CI callbacks are enabled
   - Override Grafana's admin credentials separately.

---

## Phase 3 — Temporary AWS EC2 Demo (Explicit Approval Required)

> **Cost rule:** Never run `terraform apply` until AWS account credits, region, instance eligibility, and billing alerts are checked and explicitly approved.

1. **Pre-flight checks in AWS Console:**
   - Verify account creation window / remaining free credits and region (`ap-south-1` default).
   - Set a **\$1 billing alert** before creating resources.
   - Override `instance_type` in `infra/terraform/terraform.tfvars` from the `t3.large` default in `infra/terraform/variables.tf` to a Free Tier / credit-friendly size (e.g., `t3.small` for x86 or `t4g.small` for ARM64 — match your container image architecture!).
   - Keep root EBS volume ≤ 30 GB (`gp3`).
   - Leave `allowed_ssh_cidr = ""` to prefer AWS SSM Session Manager (or restrict port `22` to `YOUR_IP/32`).
2. **Generate and review the Terraform plan (free):**
   ```bash
   cd infra/terraform
   cp terraform.tfvars.example terraform.tfvars   # edit locally; never commit
   terraform init
   terraform plan -out=tfplan
   ```
   Review every resource and estimated hourly cost.
3. **Provision the VM (only when ready to demo):**
   ```bash
   terraform apply tfplan
   ```
   `cloud-init` installs version-pinned **K3s** + **Helm**. The Security Group allows only `80`/`443` (and optional owner `/32` SSH); PostgreSQL (`5432`) and Kubernetes API (`6443`) remain closed to the public internet.
4. **Install `deployd` and monitoring on K3s:**
   - Create namespace `gs-platform` and the `ghostship-secrets` Kubernetes `Secret`.
   - Start PostgreSQL and run `alembic upgrade head`.
   - Install `deployd` via `helm upgrade --install` using `infra/helm/ghostship/`.
   - Install monitoring using `infra/observability/prometheus_values.yaml` (or trimmed `live_stack.yaml` with updated secrets).
5. **Configure URL & HTTPS:**
   - With a domain: point `*.apps.<domain>` to the EC2 public IP and configure Traefik + cert-manager (Let's Encrypt).
   - Without a domain: use `nip.io` or a free tunnel (e.g., Cloudflare Quick Tunnel) for the demo.
6. **Run the demo & collect proof:**
   - Verify sign in, register/deploy an immutable `@sha256` image, hit the live URL, test rollback on a broken release, check Grafana & 30-minute memory chart, and save raw outputs/screenshots under `docs/benchmarks/`.

---

## Phase 4 — Immediate Teardown & Leftover Audit

When the demo finishes:

```bash
cd infra/terraform
terraform destroy
```

Then manually confirm in the AWS Console that **zero** stray billable resources remain:
- EC2 instances
- EBS volumes and snapshots
- Elastic IPs
- Load balancers
- Unused S3 buckets (if `enable_s3_backups = true` was enabled)

---

## Alternative: 24/7 Free Cloud Option (Oracle Cloud Always Free)

If you later want continuous hosting without spending AWS credits:
- **Oracle Cloud `VM.Standard.A1.Flex` (Always Free):** up to **2 OCPUs + 12 GB RAM** (ARM64).
- Requires a card for identity verification (no charge inside Always Free limits), and popular regions can temporarily show *"Out of capacity"*.
- Because it is **ARM64 (`linux/arm64`)**, build Docker images for `linux/arm64` (or multi-arch `linux/amd64,linux/arm64`).
- The AWS Terraform templates in `infra/terraform/` do not target OCI, so install K3s + Helm directly on the Ubuntu VM.

