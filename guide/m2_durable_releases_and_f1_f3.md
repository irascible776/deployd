# M2 — Durable Releases, Queue, Admission & Rollback (F1–F3)

## Goal
Turn the M1 vertical slice into a **real concurrent deployment engine**:
- **F1:** Hardened PostgreSQL job queue (`FOR UPDATE SKIP LOCKED`, priorities, leases, heartbeats, retries with exponential backoff + jitter, dead-letter state, **per-environment lease-row lock with fencing epoch**).
- **F2 (basic):** Resource admission checks (CPU/RAM requests, limits, rolling-surge headroom, namespace `ResourceQuota`).
- **F3:** Health-checked rolling updates (`maxUnavailable=0, maxSurge=1`), explicit state machine, **automatic rollback** on unhealthy `v2`, and **manual rollback** to any retained revision.

## Concepts You'll Learn
- Producer-consumer pattern & `SELECT ... FOR UPDATE SKIP LOCKED`
- Leases, heartbeats, fencing epochs & stale-worker protection
- Idempotency keys & deduplication
- Explicit state machines & immutable releases
- Rolling update surge math & rollback verification
- Retry classification: transient vs. permanent errors

## Suggested Modules
```text
backend/app/
  jobs/
    job_queue.py                # claim, heartbeat, requeue_expired, mark_dead_letter
    environment_lock.py         # Postgres lease row + fencing epoch per environment
    retry_policy.py             # transient vs permanent error classifier + backoff w/ jitter
  deployments/
    state_machine.py            # Single source of truth for allowed transitions
    rollback_service.py         # Auto + manual rollback logic
  resources/
    capacity_admission.py       # Headroom checks, surge calculation, ResourceQuota builder
    placement_strategy.py       # Simple single-cluster default (interface for future multi-node)
```

## Step-by-Step Checklist

### 1. Harden `job_queue.py` (F1)
- Add columns/indexes: `priority`, `available_at`, `lease_owner`, `lease_until`, `lease_epoch`, `last_error`, `idempotency_key UNIQUE`.
- Index ready jobs on `(state, available_at, priority, id)`.
- Claim query uses `WITH candidate AS (... ORDER BY priority DESC, available_at, id FOR UPDATE SKIP LOCKED LIMIT 1)` and increments `lease_epoch` and `attempt`.
- Background heartbeat task inside the worker extends `lease_until` **only** if `id`, `state='running'`, `lease_owner`, and `lease_epoch` all match.
- Retryable errors (K8s timeout, temporary network glitch) → requeue with capped exponential backoff + jitter.
- Permanent errors (bad image ref, failed readiness, invalid port) → fail directly (no pointless retries).
- Exhausted retries (`attempt >= max_attempts`) → `dead_letter` (visible in API, manually retryable).

### 2. Add `environment_lock.py` (serialization + fencing)
- Create `environment_locks` table: `environment_id PK`, `owner_job_id`, `worker_id`, `fence_epoch`, `lease_until`.
- Two **different** environments deploy in parallel across Worker 1 and Worker 2.
- Two jobs for the **same** environment serialize cleanly — one runs, the other waits/requeues.
- Every DB state finalization checks `WHERE id = :job_id AND lease_epoch = :epoch` and `desired_generation = :gen`.

### 3. Implement `state_machine.py`
Centralize allowed transitions so impossible states throw loudly:
- `queued → validating | cancelled | superseded`
- `validating → rejected | deploying`
- `deploying → verifying | failed`
- `verifying → active | failed`
- `failed → rolling_back` (only if a prior `known_good` revision exists!)
- `rolling_back → rolled_back | rollback_failed`
- `active → superseded`

Separate **environment lifecycle state** (`running`, `updating`, `stopped`, `sleeping`, `waking`, `degraded`, `deleting`, `deleted`) from individual deployment attempt states.

### 4. Add `capacity_admission.py` (F2 basic)
- Reserve platform + monitoring + OS headroom from configured cluster budget.
- Check `requested_cpu/ram + rolling_surge` before admitting a deploy.
- Apply a Kubernetes `ResourceQuota` + `LimitRange` in each app namespace.
- Keep `placement_strategy.py` as a tiny interface returning the local cluster today — easy future hook for Round Robin / Least Allocated / Best Fit.

### 5. Implement rolling updates + verified rollback (F3)
- Configure Deployment strategy: `RollingUpdate`, `maxUnavailable: 0`, `maxSurge: 1` (when headroom permits).
- Wait for `observedGeneration >= expected`, `updatedReplicas == desired`, `availableReplicas == desired`, matching image digest, and ready endpoints.
- On timeout or failure:
  - If **first-ever deploy** (no prior revision): mark `failed` with Pod event details.
  - If **prior known-good revision exists**: transition `failed → rolling_back`, re-apply previous revision's digest + config snapshot, **verify** it's actually serving healthy, then mark `rolled_back` (or `rollback_failed` if recovery fails too).
- Manual rollback (`POST /api/v1/environments/{id}/rollback`): creates a **new** deployment attempt + new `generation` pointing to the chosen retained revision.

### 6. Verify with real concurrent worker processes
Run **two** terminals of `python -m app.worker` simultaneously against the same Postgres and `k3d` cluster!

## Debugging Tips
- **Stuck locked environment:** inspect `environment_locks` and `jobs` (`lease_until < now()`). Confirm the heartbeat loop didn't crash silently.
- **Rollback shows `rolled_back` before old version actually responds:** verify your readiness probe check inspects `observedGeneration` and actual Service endpoints, not just Deployment spec equality.
- **OOMKilled during rollout:** check `capacity_admission.py` surge math and `kubectl describe pod`.

## Acceptance Gate
- [ ] Two worker processes deploy two *different* apps concurrently without double-claiming any job.
- [ ] Duplicate `idempotency_key` returns the existing job without creating a second rollout.
- [ ] Two rapid deploys for the *same* app serialize cleanly; older one cannot overwrite newer one.
- [ ] Healthy `v1 → v2` succeeds; broken `v3` auto-rolls back to `v2` and verifies `/version` returns `v2`.
- [ ] Failed *first* deploy stays `failed` (does not invent a previous version).
- [ ] Simulated `rollback_failed` stays explicitly `rollback_failed` / `degraded`.
- [ ] Over-budget resource request is rejected cleanly with a clear error message.


## Phase 7 release checks

Follow the [probe instructions](../examples/release_probe/readme_release_probe.md) and compare with the [local run](../docs/phase7_evidence/readme_phase7_evidence.md). Verify the public response, revision IDs, observed generation and worker status independently. A running old pod can hide a failed release. When recovery stalls, inspect ReplicaSet quota events and terminating pods before increasing the timeout. See [ADR 008](../docs/decisions/008_verified_rollback.md).
