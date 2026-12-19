# demo_http

A tiny, zero-dependency stateless HTTP fixture used to test GhostShip deployments, rolling updates, readiness failures, slow startup, rollback, and CPU-based autoscaling.

- **Start reading:** [app.py](app.py), then [Dockerfile](Dockerfile).
- **Depends on:** Python 3.12 standard library only.
- **Test modes (via env vars):**
  - `APP_VERSION` (default `v1`) — returned by `/version` and `/healthz`.
  - `FAIL_READY=true` — forces `/readyz` to return `503` (simulates broken release `v3`).
  - `STARTUP_DELAY_SECONDS=10` — delays `/readyz` returning `200` after process start.
  - `MAX_CPU_BURN_MS=500` — caps `/cpu?ms=...` used during M10 HPA load tests.

