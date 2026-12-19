# reconciliation

Implements GhostShip's controller loop (F4) and owned-field drift detection (F8). Compares desired PostgreSQL state against actual Kubernetes state and always feeds corrections through the standard job queue (single-writer model).

- **Start reading:** [drift_detector.py](drift_detector.py), then [state_reconciler.py](state_reconciler.py).
- **Depends on:** `app/jobs/job_queue.py`, `app/orchestrator/kubernetes_client.py`, and `app/orchestrator/manifest_builder.py`.

