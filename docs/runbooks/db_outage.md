# Runbook — PostgreSQL Outage

## Symptom
`/readyz` on GhostShip API returns `503`; workers log connection errors and stop claiming jobs.

## Checks
```bash
docker ps -a --filter name=ghostship-postgres
docker logs ghostship-postgres --tail=50
```
*(Existing already-running hosted apps inside Kubernetes keep serving traffic independently!)*

## Safe Fix
1. Restart PostgreSQL (`docker start ghostship-postgres` locally, or check EBS volume + Postgres Pod on EC2).
2. Confirm `/readyz` returns `200`.
3. Workers automatically resume claiming queued jobs and sweeping expired leases; the reconciler will detect any drift from while DB was down.

## Verify Recovery
`GET /readyz` returns `{"status": "ready"}`, queued jobs drain, and `observation_stale` clears to `false`.

