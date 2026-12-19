# app

Will hold GhostShip's Python control plane and worker modules (organized by domain in `snake_case`, keeping business rules decoupled from FastAPI, SQLAlchemy, and Kubernetes SDK calls).

- **Start reading:** `config.py`, then `main.py` (API) and `worker.py` (deployment worker) once created in M1.
- **Depends on:** PostgreSQL (via SQLAlchemy) and Kubernetes Python client.

