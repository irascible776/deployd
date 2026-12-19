# jobs

Owns GhostShip's persistent PostgreSQL job queue (F1), per-environment lease-row lock with fencing epochs (ADR 002), and transient vs. permanent retry backoff policy.

- **Start reading:** [job_queue.py](job_queue.py), then [environment_lock.py](environment_lock.py) and [retry_policy.py](retry_policy.py).
- **Depends on:** `app/db/models.py`, `app/errors.py`, and PostgreSQL row-level locking (`FOR UPDATE SKIP LOCKED`).

