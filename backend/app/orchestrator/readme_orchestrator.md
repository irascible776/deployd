# orchestrator

Owns Kubernetes manifest generation, thin K8s API operations, rollout verification, and the main worker execution checklist.

- **Start reading:** [manifest_builder.py](manifest_builder.py), then [kubernetes_client.py](kubernetes_client.py) and [deployment_worker.py](deployment_worker.py).
- **Depends on:** `app/config.py`, `app/deployments/`, `app/jobs/`, `app/resources/`, and the `kubernetes` Python client.

