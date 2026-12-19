# Runbook — Stuck Job Lease or Dead-Letter Job

## Symptom
Jobs stay in `running` past `job_lease_seconds` (30s) or move to `dead_letter`.

## Checks
```sql
SELECT id, environment_id, job_type, state, attempt, max_attempts, lease_owner, lease_until, last_error_code
FROM jobs
WHERE state IN ('running', 'dead_letter')
ORDER BY updated_at DESC;

SELECT * FROM environment_locks WHERE owner_job_id IS NOT NULL;
```
Check worker logs for `Heartbeat renewal failed` or `Aborting stale worker execution`.

## Common Causes & Safe Fix
- **Worker crashed (`SIGKILL`):** wait for `lease_sweeper` (runs every `5s`) to requeue the job and clear the expired lock automatically.
- **Job reached `dead_letter`:** read `last_error_code` / `last_error`, fix the root cause (e.g., unreachable cluster/registry), then call `POST /api/v1/jobs/{job_id}/retry`.

## Verify Recovery
Confirm job transitions `queued → running → succeeded` and `environment_locks.owner_job_id` returns to `NULL`.

