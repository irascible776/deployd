# GhostShip workspace rules

GhostShip is a personal, self-hosted cloud deployment platform for trusted, Dockerfile-based stateless HTTP applications. It automates the path from a GitHub commit or container image digest to a healthy Kubernetes-backed URL with release history, rollback, reconciliation, observability, PR previews, hibernation, and autoscaling.

Preserve the finalized architecture and code-style rules below unless the owner explicitly changes them.

Reference planning docs live in [GhostShip_Codex_Handoff](GhostShip_Codex_Handoff/README.md). Step-by-step phase guides live in [guide/](guide/readme_guide.md). DevOps study links live in [DEVOPS_LEARNING_GUIDE.md](DEVOPS_LEARNING_GUIDE.md).

---

## Finalized architecture & locked decisions

- **Core stack:** Modular **FastAPI** monolith + independently running **Python worker processes** from the same codebase, **PostgreSQL** (state, history, and durable job queue — no Redis initially), **SQLAlchemy + Alembic**, **Next.js + TypeScript + Tailwind + shadcn/ui**, **SSE** for live events/logs, **Kubernetes via K3s** (**k3d** locally), **Docker** builds in **GitHub Actions** → **GHCR** (deployed by immutable `@sha256` digest), **Traefik** Ingress, **Prometheus + Grafana**, **Helm** (platform/monitoring installs), and **Terraform + AWS EC2** (conditional cloud demo).
- **No premature microservices:** Scale workers horizontally by running multiple `python -m app.worker` processes against the same PostgreSQL DB and Kubernetes API. Only split out a separate service when its runtime/traffic profile genuinely differs (e.g., the Ghost Mode **wake gateway** in M9).
- **Ownership boundary:** GitHub Actions runs CI (tests, Docker build, push to GHCR). GhostShip workers run CD (admission, ordering, K8s API apply, health verification, rollback, reconciliation). Kubernetes handles scheduling, container runtime (`containerd`), probes, and rolling pod replacement.
- **Per-environment locking:** Use a **PostgreSQL lease row with a monotonically increasing fencing epoch** (not session advisory locks) so locks survive pooled connections, support heartbeats, and reject stale worker DB writes cleanly.
- **GitHub build handoff (`D09` Option A):** Authenticated GitHub Actions callback carries the exact `@sha256` image digest. Verify repo, workflow path, commit/ref, and **terminal successful run** via the GitHub API before making the build eligible. Match against current `desired_sha` and `desired_generation`.
- **Auth & secrets (`D20`):** Single-operator login initially (hashed password + signed HTTP-only session cookie), keeping `users` and `owner_id` ownership checks in schema/API from day one. Encrypt stored secret values in PostgreSQL using a master key from environment config, and mount them via Kubernetes `Secret` objects. Never copy production secrets into PR previews.
- **Centralized default timings & limits (`D17` — keep tunable in `backend/app/config.py`):**
  - `job_lease_seconds = 30`
  - `job_heartbeat_seconds = 10`
  - `job_max_attempts = 3`
  - `rollout_timeout_seconds = 90`
  - `reconcile_interval_seconds = 30`
  - `preview_max_per_project = 2`
  - `idle_hibernate_threshold_seconds = 1800` (`60` override for demos)
- **Key core features (F1–F6 + F7/F8):**
  - **F1:** Persistent PostgreSQL deployment queue (`FOR UPDATE SKIP LOCKED`, priorities, leases, heartbeats, bounded retries with backoff+jitter, dead-letter state, crash recovery).
  - **F2:** Basic CPU/RAM admission checks, requests/limits, and namespace quotas now. Keep a simple placement interface so multi-server Round Robin / Least Allocated / Best Fit can be added later.
  - **F3:** Readiness-gated rolling updates (`maxUnavailable=0, maxSurge=1` when capacity allows) + verified automatic/manual rollback to retained immutable revisions. Measure availability under `k6`; never assume zero downtime.
  - **F4 (+ F8):** Periodic desired-vs-actual reconciliation loop feeding the same worker queue (never two conflicting writers). Detect and optionally repair drift on owned fields only.
  - **F5 (Ghost Mode):** Opt-in scale-to-zero for eligible stateless HTTP apps + always-on wake gateway + **single-flight Postgres wake job** + wake page / `503 Retry-After`. No silent replay of non-idempotent requests. Never wake explicitly stopped/deleted apps.
  - **F6 (HPA):** CPU-based Kubernetes HPA (`min`, `max`, target CPU; requires `metrics-server` and CPU requests). Reconciler ignores HPA-owned `replicas`. **Mutually exclusive with Ghost Mode per environment** initially.
  - **F7:** Persisted deployment lifecycle events + bounded live Pod logs via SSE (Loki optional later).

---

## Code writing style (readability & debuggability first)

Adapted from Utkarsh's Ecotone workspace conventions — optimize for code a human can read straight down, reason about, and debug at 2 AM:

1. **Plain, domain-accurate names:**
   - Use lowercase, underscore-separated (`snake_case`) file and folder names everywhere: e.g., `job_queue.py`, `deployment_worker.py`, `state_reconciler.py`, `environment_lock.py`, `rollout_verifier.py`, `github_webhook.py`, `wake_gateway/`, `deployment_history/`.
   - Use `snake_case` for Python functions/variables and `camelCase` for TypeScript functions/variables.
2. **Descriptive function names, even if long:**
   - Prefer names that tell the reader exactly what happens without jumping into the function body:
     - Python: `claim_next_queued_deployment_job()`, `reject_stale_build_for_older_generation()`, `rollback_environment_to_last_known_good_revision()`
     - TypeScript: `subscribeToDeploymentEventStream()`, `formatObservedEnvironmentStatus()`
3. **Top-to-bottom readability:**
   - Write main workflows (request handler, worker step, reconcile pass, rollout watcher) so they read like a clear checklist from top to bottom.
   - Prefer simple, explicit `if`/`for`/helper steps over clever one-liners, dense comprehensions, metaprogramming, decorators hiding behavior, or premature generic abstractions.
   - Keep functions focused and avoid deep nesting (use early returns with clear failure reasons).
4. **One clear home per rule:**
   - Each business rule (state transitions, generation fencing, capacity math, hostname/label generation, retry classification, secret redaction) lives in **one** module. Don't duplicate rules across API, worker, and UI.
   - Keep core domain logic decoupled from FastAPI, SQLAlchemy sessions, and the Kubernetes SDK wherever practical so it is trivial to unit test and debug.
5. **Debuggable by default:**
   - Use structured logs with correlation fields (`request_id`, `job_id`, `deployment_id`, `environment_id`, `generation`, `worker_id`, `lease_epoch`). Never log secrets, tokens, or raw auth headers.
   - Return explicit, human-readable error codes and reasons in both API responses and `deployment_events` rows.
   - Keep all magic numbers (timeouts, leases, retry caps, quotas, thresholds) centralized in `backend/app/config.py`.
   - Use typed Python (type hints + Pydantic/SQLAlchemy types) and strict TypeScript.
   - Never silently swallow exceptions (`except Exception: pass`). Classify errors as **transient/retryable** vs. **permanent/terminal**.
6. **Folder documentation & root walkthrough:**
   - Every maintained project folder gets a short `readme_<foldername>.md` explaining:
     1. What the folder is responsible for
     2. Which file to start reading first
     3. What it depends on
   - Once implementation starts, keep the root `README.md` tracing **one full end-to-end example** (from Git push / digest submit → DB job → worker claim → K8s rollout/verify → UI/SSE display).
7. **Simple vertical slice first:**
   - Build and verify the smallest end-to-end path (`M1`: digest → DB job → worker → K8s → live URL) before adding CI, UI polish, previews, Ghost Mode, or HPA.

---

## Engineering invariants & safety rules

- **No exactly-once claims across DB and Kubernetes:** PostgreSQL and Kubernetes cannot commit in one transaction. Design for at-least-once attempts, deterministic owned resource names, ownership labels/annotations, read-after-write observation, conditional DB updates (`generation` + `lease_epoch`), and reconciliation.
- **Keep DB transactions short:** Never hold a database transaction open while waiting on HTTP calls, GHCR pulls, or Kubernetes rollout watches.
- **No arbitrary shell execution:** Use the typed Kubernetes Python client (`kubernetes`) with scoped RBAC — never assemble `kubectl` commands from user input.
- **Scoped ownership & deletion safety:** Every GhostShip-created K8s object carries deterministic names and ownership labels. Never delete or modify resources lacking GhostShip ownership labels.
- **Security boundary:** Trusted repos/images only. Reject unknown repos, disallowed workflows/refs, invalid HMAC signatures, and fork PRs by default. Run hosted apps non-root, no privileged mode, no host mounts, no Docker socket, and disable service account token automounting unless required.
- **No hardcoded secrets:** Keep credentials, tokens, master keys, and kubeconfigs out of Git, code, logs, metrics, and API responses.
- **Local first; explicit authorization for cloud costs:** Always develop and test on local `k3d` first. Terraform templates can be written and planned anytime, but **never run `terraform apply` or provision paid/credit-consuming AWS resources without explicit owner approval**. Verify account, region, credits, and cleanup steps first.
- **Honest status & metrics:** Never fabricate metrics, screenshots, or CV claims. Keep targets (`70%`, `<30s`, `60%`) labeled as targets until verified by reproducible benchmark runs stored with raw output and exact commit SHA.

---

## Testing & delivery rules

- Test meaningful behavior at every milestone with real PostgreSQL and local `k3d` integration tests where applicable; clearly label mocked unit tests as mocks.
- Use injectable clock and thin adapter interfaces for Kubernetes and GitHub so race conditions, retries, timeouts, and state machines are deterministically testable.
- Must-have invariant tests:
  - Duplicate webhook / idempotency key creates only one logical job.
  - Two workers claiming simultaneously never grab the same job lease.
  - Older build finishing late cannot overwrite a newer `desired_generation`.
  - Worker crash *before* and *after* K8s apply recovers cleanly without duplicates or false `active` status.
  - Stale worker with expired `lease_epoch` cannot finalize DB state.
  - Broken `v2` triggers verified rollback to `v1`; failed first deploy stays `failed`; failed rollback stays `rollback_failed`.
  - Closed PR with in-flight build never resurrects, and preview namespaces never contain production secrets.
  - 100 concurrent requests to a sleeping Ghost Mode app trigger exactly **one** logical wake job.
  - Reconciler never fights an HPA-managed `replicas` field.
- Update the matching file inside `guide/` and `docs/decisions/` (ADRs) when a phase completes or a design decision changes.

---

## Collaboration mode

- When discussing architecture or plans, explain in simple English and do not write code until asked.
- When authorized to implement a milestone, work through it step by step, verify each gate, keep code simple and debuggable, and clearly report verified results, trade-offs, and any blockers.

