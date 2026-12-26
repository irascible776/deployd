# logs

Owns durable deployment lifecycle event recording, Server-Sent Events (SSE) streaming with `Last-Event-ID` resume support, and bounded live Kubernetes Pod log streaming.

- **Start reading:** [event_stream.py](event_stream.py), then [pod_log_stream.py](pod_log_stream.py).
- **Depends on:** `app/db/models.py`, `app/logging_config.py`, and `app/orchestrator/kubernetes_client.py`.


For application log delivery, start with pod_log_stream.py. The Kubernetes adapter returns timestamped records. On reconnect the generator scans the bounded snapshot for Last-Event-ID. A gap event indicates the cursor is no longer available. See ADR 007.
