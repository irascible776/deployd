# backend

Responsible for GhostShip's modular FastAPI control plane, background deployment worker(s), reconciler, database migrations, and automated backend tests.

- **Start reading:** `app/` (starting in M1 with `app/config.py`, `app/main.py`, and `app/worker.py`).
- **Depends on:** PostgreSQL, the Kubernetes API (`k3d` locally, K3s on EC2), and GitHub API (starting M3).

