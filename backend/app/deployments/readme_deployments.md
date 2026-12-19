# deployments

Owns deployment lifecycle rules, the canonical state machine, and atomic enqueue/rollback services.

- **Start reading:** [state_machine.py](state_machine.py).
- **Depends on:** `app/db/models.py`, `app/errors.py`, and `app/jobs/job_queue.py`.

