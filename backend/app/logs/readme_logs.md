# logs

Owns durable deployment lifecycle event recording, Server-Sent Events (SSE) streaming with `Last-Event-ID` resume support, and bounded live Kubernetes Pod log streaming.

- **Start reading:** [event_stream.py](event_stream.py), then [pod_log_stream.py](pod_log_stream.py).
- **Depends on:** `app/db/models.py`, `app/logging_config.py`, and `app/orchestrator/kubernetes_client.py`.

