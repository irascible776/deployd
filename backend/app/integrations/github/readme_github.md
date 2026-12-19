# github

Implements GitHub webhook intake (HMAC-SHA256 verification + delivery deduplication), Option A authenticated build-result callbacks verified against the GitHub API (ADR 003), generation fencing against stale builds, and trusted same-repo PR preview lifecycle (M8).

- **Start reading:** [webhook_handler.py](webhook_handler.py), then [build_callback_handler.py](build_callback_handler.py) and [github_api_client.py](github_api_client.py).
- **Depends on:** `httpx`, `app/deployments/deployment_service.py`, `app/jobs/job_queue.py`, and `app/orchestrator/manifest_builder.py`.

