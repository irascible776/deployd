# wake_gateway

Lightweight standalone HTTP reverse proxy for **Ghost Mode** (F5 / M9). Runs on the data path of opt-in hibernating environments so Traefik never has to flip Ingress rules at sleep time.

- **Start reading:** [main.py](main.py).
- **Depends on:** FastAPI, `httpx`, and GhostShip's internal `/internal/*` API (authenticated by `X-GhostShip-Internal-Token`).
- **Safety:** Browser `GET`/`HEAD` requests receive a lightweight wake page while waking; API/non-browser clients receive `503 Service Unavailable` with `Retry-After`. Non-idempotent requests (`POST`/`PUT`/`PATCH`/`DELETE`) are **never** silently buffered or replayed.

