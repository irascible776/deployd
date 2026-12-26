# M5 — Reliability, Reconciliation & Drift Detection (F4 + F8)

## Goal
Make GhostShip **genuinely crash-safe and self-healing**:
- **F4 (State Reconciliation):** Handle the hard distributed-systems gap where PostgreSQL and Kubernetes cannot commit together — e.g., worker dies *after* creating K8s resources but *before* updating Postgres.
- **F8 (Basic Drift Detection):** Detect when someone manually modifies a GhostShip-owned field with `kubectl` (replicas, memory limit, image) and report or repair it according to policy.

## Concepts You'll Learn
- Controller / Reconciliation loop pattern
- Eventual consistency between two non-transactional systems (DB + K8s)
- Crash recovery & lease expiry sweeping
- Owned-field comparison vs. ignoring K8s-defaulted / HPA-managed fields
- Single-writer principle (reconciler enqueues jobs — never mutates directly alongside workers!)

## Suggested Modules
```text
backend/app/
  reconciliation/
    state_reconciler.py         # Periodic loop: compare desired vs actual, enqueue jobs
    drift_detector.py           # Pure diff function comparing owned fields only
    lease_sweeper.py            # Requeue expired job leases or move to dead_letter
```

## Step-by-Step Checklist

### 1. Add `lease_sweeper.py`
Every few seconds, find jobs where `state = 'running'` AND `lease_until < now()`:
- If `attempt < max_attempts`: reset to `queued` with brief backoff (preserving `attempt` count so retries remain bounded).
- If `attempt >= max_attempts`: mark `dead_letter` and emit a clear `deployment_events` record.
- Release any orphaned `environment_locks` whose owner job no longer holds a valid lease.

### 2. Implement pure `drift_detector.py` (F8)
Given `(desired_spec, actual_k8s_objects)`, compare **only fields GhostShip owns**:
- Object existence (Deployment, Service, Ingress, ConfigMap, Secret)
- Container image digest
- CPU/RAM requests & limits
- Port & readiness probe path
- `replicas` (**skip this field when `scaling_mode == 'hpa'`**, otherwise you'll fight HPA in `M10`!)
- Ignore K8s server-managed fields (`status`, `resourceVersion`, `managedFields`, timestamps).

Return a clean list of `DriftItem(field, desired, actual, severity)`.

### 3. Implement `state_reconciler.py` (F4)
Run every `reconcile_interval_seconds` (default `30s`). For each managed environment:
1. Read desired state from Postgres (`desired_state`, `desired_revision_id`, `desired_generation`, `tombstone`).
2. Read actual K8s objects filtered by GhostShip ownership labels.
3. Classify mismatch and **enqueue a normal worker job** (with a deduped `idempotency_key` so reconciliation never spams duplicate jobs):
   - **Worker crashed after apply, DB still `deploying`:** observe matching `generation` + digest → resume verification and finalize DB!
   - **Desired `running`, owned Deployment missing:** enqueue repair deploy.
   - **Desired `deleted` (tombstone), owned resources remain:** enqueue idempotent cleanup.
   - **Managed-field drift detected:** record `drift_detected` event + surface in API/UI; if auto-repair is enabled on that env, enqueue reconcile job.
   - **Foreign unlabeled resource conflicts:** do **not** delete it — mark conflict and alert operator!
   - **K8s API unreachable:** mark observation `stale`, back off — never guess destructively!

### 4. Verify with real fault injection
Don't just mock this! Test with a controlled test-only hook (or pause point) in the worker:
- Kill worker (`SIGKILL`) **before** K8s apply → lease expires → next worker completes deploy.
- Kill worker (`SIGKILL`) **after** K8s apply, **before** DB update → reconciler observes K8s → marks verified `active` without creating duplicates.
- Freeze/pause old worker until lease expires, then unfreeze → conditional DB update (`lease_epoch`) rejects stale completion!
- Manually run `kubectl scale --replicas=4` or `kubectl set image` → reconciler catches drift.

## Debugging Tips
- **Reconciler thrashing / infinite job loop:** verify your `idempotency_key` includes `(env_id, generation, reason)` and that you're ignoring K8s-defaulted fields!
- **False `active` status after crash:** never mark `active` just because Deployment exists — always verify `observedGeneration`, image digest, and ready endpoints.

## Acceptance Gate
- [ ] Worker `SIGKILL` before K8s apply recovers cleanly via lease expiry.
- [ ] Worker `SIGKILL` after K8s apply recovers cleanly without duplicate objects or false `active`.
- [ ] Stale worker with expired `lease_epoch` is rejected by conditional DB update.
- [ ] Deleting the app Deployment manually with `kubectl` is detected (and repaired when auto-repair is on).
- [ ] Manual memory/image drift is reported cleanly in API/UI; foreign unlabeled resources are untouched.
- [ ] K8s API outage marks state `stale` without deleting anything.


## Application access rules

Compare the owned isolate-environment NetworkPolicy against the same policy spec used for deployment. A missing or changed policy appears as network_policy drift. When repair is enabled, the worker handles policy-only changes as network jobs and reads the latest caller grants under the lease. Check the ownership labels before repairing a conflict. See [ADR 006](../docs/decisions/006_private_application_links.md).

Phase 8 compares Deployment intent, Service existence and NetworkPolicy ownership. The observation pass reads Kubernetes before locking the environment row. A generation check drops outdated samples. A fenced worker handles repair through the normal queue. Completed repairs allow a later incident to enqueue another job. An exhausted repair blocks repeat attempts for that drift signature and generation. Use the environment overview to inspect desired state, observed generation and observation age.
