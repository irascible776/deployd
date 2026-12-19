# Runbook — Unhealthy Deployment / Rollback

## Symptom
Deployment ends as `failed`, `rolled_back`, or `rollback_failed`; environment shows `degraded`.

## Checks
1. Inspect persisted events in GhostShip UI or `GET /api/v1/deployments/{id}/events`.
2. Check Pod readiness & events:
   ```bash
   kubectl get pods,endpoints -n <namespace>
   kubectl describe pod -n <namespace> -l app=app
   kubectl logs -n <namespace> -l app=app --tail=100
   kubectl logs -n <namespace> -l app=app --previous --tail=100
   ```
3. Check Grafana panels: HTTP 5xx rate, P95 latency, Pod restarts, memory vs. limit.

## Common Causes & Safe Fix
- **`/readyz` returning 503:** bad env var, missing dependency, or broken release. Fix code/config and deploy a new revision.
- **OOMKilled (exit code 137):** increase `memory_limit_mib` via `PATCH /api/v1/environments/{id}/resources` and redeploy.
- **`rollback_failed`:** verify the retained revision image still exists in GHCR/local cluster and manually trigger `POST /rollback` to a known-good revision once fixed.

## Verify Recovery
Confirm deployment status is `active` or `rolled_back`, `ready_endpoint_count >= 1`, and `/readyz` returns `200` through Traefik.

