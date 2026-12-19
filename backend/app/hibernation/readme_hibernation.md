# hibernation

Implements Ghost Mode (F5 / M9): idle eligibility checks and PostgreSQL-backed **single-flight wake-up** so 100 concurrent requests to a sleeping app create exactly one logical wake job.

- **Start reading:** [wake_coordinator.py](wake_coordinator.py), then [idle_watcher.py](idle_watcher.py).
- **Depends on:** `app/db/models.py`, `app/jobs/job_queue.py`, and ADR 005 (`scaling_mode == 'hibernate'`).

