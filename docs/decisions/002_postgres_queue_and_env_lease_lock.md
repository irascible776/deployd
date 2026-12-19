# ADR 002 — PostgreSQL Job Queue and Per-Environment Lease Row with Fencing Epoch

- **Status:** Accepted (19 December 2026)
- **Deciders:** Utkarsh (owner)

## Context
GhostShip needs concurrent deployment workers (F1), crash recovery, bounded retries, dead-letter handling, and strict serialization of all mutations targeting the same environment (deploy, rollback, stop, wake, delete, reconcile). We also want zero unnecessary extra infrastructure dependencies initially.

## Decision
1. **Queue:** Use a **PostgreSQL jobs table** claimed via `SELECT ... FOR UPDATE SKIP LOCKED`, with priorities, `lease_owner`, `lease_until`, `lease_epoch`, heartbeats, capped exponential backoff + jitter, and a `dead_letter` terminal state. No Redis initially.
2. **Per-environment locking:** Use a **PostgreSQL lease row (`environment_locks`) with a monotonically increasing fencing epoch (`fence_epoch`)** rather than session-level advisory locks.
3. **Stale-worker protection:** DB writes finalizing a job or deployment must conditionally match `lease_epoch` and `desired_generation`. Because PostgreSQL and Kubernetes cannot share a transaction, apply deterministic owned resources, read-after-write observe state, and recover residual races via reconciliation (F4).

## Alternatives Considered
- **Redis / Celery / RabbitMQ:** Deferred — adds a second state system and prevents atomic `revision + deployment + job` creation in one DB transaction. Revisit only if measured queue contention justifies it.
- **PostgreSQL session advisory locks:** Rejected as primary lock — requires a dedicated non-pooled DB connection per lock holder and breaks with transaction-pooling proxies.

## Consequences
- One ACID transaction inserts `revision + deployment + job` atomically.
- Different environments deploy in parallel across multiple workers; same-environment operations serialize cleanly.
- At-least-once execution (never claim exactly-once side effects across DB and Kubernetes).

