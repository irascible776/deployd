# monitoring

Defines low-cardinality Prometheus metrics for GhostShip's control plane and workers, plus a bounded HTTP client to query Prometheus for dashboard summary cards.

- **Start reading:** [metrics_registry.py](metrics_registry.py), then [prometheus_client.py](prometheus_client.py).
- **Depends on:** `prometheus-client`, `httpx`, and `app/config.py`.

