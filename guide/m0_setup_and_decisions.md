# M0 — Setup, Local Environment & Locked Decisions

## Goal
Verify local tooling, spin up a clean, repeatable local Kubernetes cluster (`k3d`), confirm `NetworkPolicy` works, create the minimal repo layout, and record our finalized architecture decisions before writing app code.

**Cost:** \$0 (local only).

## Concepts You'll Learn
- Docker Engine vs. `containerd` inside K3s/`k3d`
- Local Kubernetes clusters with `k3d` + `kubectl` contexts
- Cluster namespaces, Ingress controller (Traefik), and CNI `NetworkPolicy`
- Architecture Decision Records (ADRs)

## Step-by-Step Checklist

### 1. Check installed tools & machine headroom
Run and record versions:
```bash
docker version
kubectl version --client
k3d version
python3 --version
node --version
free -h
df -h
```
- Install any missing CLI (`k3d`, `kubectl`, `helm`, `uv` or `poetry`/`venv`) before starting `M1`.
- Confirm you have enough free RAM for `k3d` + Postgres + demo apps (and later Prometheus/Grafana in `M6`).

### 2. Create the minimal repo skeleton
Only create folders we actually need right now (grow organically per milestone):
```text
backend/app/
backend/migrations/
backend/tests/
examples/demo_http/
infra/local/
docs/decisions/
```
Give each maintained folder a short `readme_<foldername>.md`.

### 3. Record locked ADRs in `docs/decisions/`
Create concise markdown ADRs for the decisions finalized in [../AGENTS.md](../AGENTS.md):
- `001_k3s_and_modular_monolith.md`
- `002_postgres_queue_and_env_lease_lock.md`
- `003_github_callback_verification_option_a.md`
- `004_auth_and_encrypted_secrets.md`
- `005_hpa_and_ghost_mode_exclusivity.md`

### 4. Write repeatable local cluster scripts (`infra/local/`)
- `start_local_cluster.sh`: creates a `k3d` cluster named `ghostship`, maps host port (e.g., `8080:80` / `8443:443`) to Traefik, waits until nodes and Traefik are Ready.
- `stop_local_cluster.sh`: cleanly deletes only the `ghostship` cluster (never touches unrelated clusters).
- Verify:
  ```bash
  kubectl get nodes
  kubectl get pods -A
  ```

### 5. Verify `NetworkPolicy` support early
Before relying on `NetworkPolicy` in `M8` / security tests, confirm `k3d`'s default CNI (Flannel + kube-router) actually blocks cross-namespace traffic with a quick throwaway test pod, and delete the test namespace afterward.

### 6. Build the tiny demo HTTP fixture (`examples/demo_http/`)
Create a tiny, fast, non-root Dockerfile HTTP app (FastAPI or Python stdlib) with:
- `GET /healthz` → process alive (`200`)
- `GET /readyz` → readiness check (`200`, or `503` when `FAIL_READY=true`)
- `GET /version` → returns `{"version": "<APP_VERSION>", "pod": "<HOSTNAME>"}`
- Optional flags: `STARTUP_DELAY_SECONDS`, `CPU_BURN_MS` (for `M10` HPA tests later).

Build tags for testing: `v1` (healthy), `v2` (healthy), `v3` (broken readiness).

## Debugging Tips
- **`k3d` port already in use:** pick `8080:80` instead of `80:80`, or stop whatever local server holds the port.
- **`kubectl` talking to wrong cluster:** run `kubectl config current-context` and confirm it's `k3d-ghostship`.
- **Docker permission denied:** verify user is in the `docker` group or Docker Desktop/daemon is running.

## Acceptance Gate
- [x] Tool versions & headroom checked (recorded below).
- [x] Real Docker Engine (`29.1.3`), `kubectl` (`v1.38.0`), `k3d` (`v5.9.0`), and `helm` (`v4.3.3`) installed (`~/.local/bin/docker` shim moved to `~/.local/bin/polypulse-docker-shim`).
- [x] Minimal repo skeleton, `readme_<foldername>.md` files, `.gitignore`, `.env.example`, and 5 ADRs created.
- [x] `infra/local/*.sh` scripts created and syntax-checked (`bash -n`).
- [x] `examples/demo_http` implemented as non-root Dockerfile + stdlib HTTP app and passes 5/5 unit tests.
- [x] `infra/local/start_local_cluster.sh` brings up a Ready `k3d-ghostship` cluster with Traefik, CoreDNS, `local-path-provisioner`, and `metrics-server` running.
- [x] `infra/local/verify_network_policy.sh` **PASSED**: cross-namespace ingress was blocked by `NetworkPolicy` and throwaway namespaces cleaned up.
- [x] `ghostship-demo-http:v1` container image built (non-root `uid=10001`), verified, and imported into `k3d-ghostship`.
- [x] No paid cloud resources created.

## Recorded Environment Check (19 Dec 2026)
- **OS:** Linux Mint 22.3 (Ubuntu 24.04 `noble` base)
- **CPU / RAM / Disk:** 4 cores, 7.7 GiB RAM (~2.7 GiB free with `k3d-ghostship` running, 9.8 GiB swap), 23 GiB free disk (82G / 111G used)
- **Installed:** `git 2.43.0`, `docker 29.1.3` (`overlayfs`, cgroup v2), `python3 3.12.3`, `uv 0.13.7`, `node v24.24.0`, `npm 11.21.3`, `kubectl v1.38.0`, `k3d v5.9.0` (`k3s v1.35.5-k3s1`), `helm v4.3.3+gcd79a89`, native PostgreSQL 16 under `~/.local/share/postgresql-16`
- **Shim note:** PolyPulse's old shell shim was preserved at `/home/utkarsh/.local/bin/polypulse-docker-shim` so `/usr/bin/docker` is used directly.
- **Demo fixture digest:** `ghostship-demo-http@sha256:7dfc132a8035b68dc474e26d4e0923253e2a3c8eaf30cfe8f852ce08b864efd6` (`v1`/`v2`/`v3` behavior controlled via `APP_VERSION` / `FAIL_READY` / `STARTUP_DELAY_SECONDS`). Note: after `k3d image import`, also tag the digest ref in `k3d-ghostship-server-0` containerd (`ctr -n k8s.io images tag docker.io/library/ghostship-demo-http:v1 docker.io/library/ghostship-demo-http@sha256:...`) so K3s resolves immutable `@sha256` refs offline without a registry.
- **Deferred tools (not needed yet):** `terraform` (M7), `k6` (M2/M11), `psql` on `PATH`.
- **Docker group note:** User `utkarsh` was added to the `docker` group; log out/in (or use `newgrp docker` / `sg docker -c ...`) in terminals started before the install.

