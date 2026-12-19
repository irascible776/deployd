"""Standalone Ghost Mode wake gateway proxy (F5 / M9).

Routes requests for opt-in hibernating apps:
- Running -> forwards request to the app's Kubernetes Service and tracks activity/in-flight count.
- Sleeping / Waking -> triggers ONE single-flight wake job via control plane, returns wake HTML
  for browser GET/HEAD or 503 + Retry-After for API clients.
- Stopped / Deleted -> returns clear 503/404 without auto-waking.
- Never silently buffers or replays non-idempotent requests (POST/PUT/PATCH/DELETE).
"""

from __future__ import annotations

import html
import os
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse

CONTROL_PLANE_URL = os.getenv("CONTROL_PLANE_URL", "http://127.0.0.1:8000").rstrip("/")
INTERNAL_API_TOKEN = os.getenv("INTERNAL_API_TOKEN", "local-dev-internal-token-change-in-production")
PROXY_TIMEOUT_SECONDS = float(os.getenv("PROXY_TIMEOUT_SECONDS", "15.0"))
MAX_REQUEST_BODY_BYTES = int(os.getenv("MAX_REQUEST_BODY_BYTES", str(5 * 1024 * 1024)))
SAFE_IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

_shared_client: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _shared_client
    _shared_client = httpx.AsyncClient(
        timeout=PROXY_TIMEOUT_SECONDS,
        limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
    )
    try:
        yield
    finally:
        await _shared_client.aclose()
        _shared_client = None


app = FastAPI(title="GhostShip Wake Gateway", version="0.1.0", lifespan=lifespan)


def _get_client() -> httpx.AsyncClient:
    if _shared_client is None:
        return httpx.AsyncClient(timeout=PROXY_TIMEOUT_SECONDS)
    return _shared_client


def _internal_headers() -> dict[str, str]:
    return {"X-GhostShip-Internal-Token": INTERNAL_API_TOKEN}


def _wants_html_wake_page(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return request.method in ("GET", "HEAD") and "text/html" in accept


def _render_wake_page(hostname: str, retry_after_seconds: int) -> str:
    safe_host = html.escape(hostname)
    delay_ms = max(1, retry_after_seconds) * 1000
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Waking {safe_host} | GhostShip</title>
  <meta http-equiv="refresh" content="{max(1, retry_after_seconds)}" />
  <style>
    body {{ font-family: system-ui, sans-serif; background: #0b1120; color: #e2e8f0;
           display: grid; place-items: center; min-height: 100vh; margin: 0; }}
    .card {{ background: #111827; border: 1px solid #1f2937; border-radius: 12px;
            padding: 2rem; max-width: 440px; text-align: center; }}
    p {{ color: #94a3b8; line-height: 1.5; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Waking {safe_host}</h1>
    <p>This app was hibernated by GhostShip Ghost Mode to free idle capacity. Starting it now...</p>
    <p>Retrying automatically in {max(1, retry_after_seconds)}s.</p>
  </div>
  <script>setTimeout(() => window.location.reload(), {delay_ms});</script>
</body>
</html>"""


def _build_wake_pending_response(
    request: Request,
    hostname: str,
    wake_payload: dict[str, Any],
) -> Response:
    retry_after = max(1, int(wake_payload.get("retry_after_seconds", 3)))
    headers = {"Retry-After": str(retry_after)}

    if _wants_html_wake_page(request):
        return HTMLResponse(
            content=_render_wake_page(hostname, retry_after),
            status_code=503,
            headers=headers,
        )

    is_safe = request.method in SAFE_IDEMPOTENT_METHODS
    return JSONResponse(
        status_code=503,
        headers=headers,
        content={
            "status": wake_payload.get("outcome", "wake_in_progress"),
            "environment_status": wake_payload.get("environment_status", "waking"),
            "wake_epoch": wake_payload.get("wake_epoch"),
            "job_id": wake_payload.get("job_id"),
            "retry_after_seconds": retry_after,
            "safe_to_retry": is_safe,
            "message": (
                "Application is waking up; retry after the indicated delay."
                if is_safe
                else "Application is waking up; non-idempotent request was NOT replayed."
            ),
        },
    )


async def _update_activity(
    client: httpx.AsyncClient,
    environment_id: str,
    *,
    in_flight_delta: int,
    touch_activity: bool = True,
) -> None:
    try:
        await client.post(
            f"{CONTROL_PLANE_URL}/internal/environments/{environment_id}/activity",
            headers=_internal_headers(),
            json={"in_flight_delta": in_flight_delta, "touch_activity": touch_activity},
            timeout=2.0,
        )
    except httpx.HTTPError:
        pass


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "alive", "component": "wake_gateway"}


@app.api_route(
    "/{full_path:path}",
    methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
)
async def proxy_or_wake(request: Request, full_path: str) -> Response:
    host = request.headers.get("host", "")
    client = _get_client()
    # Single HTTP hop: resolve hostname AND trigger/join single-flight wake atomically.
    try:
        resolve_resp = await client.post(
            f"{CONTROL_PLANE_URL}/internal/routes/check-or-wake",
            params={"host": host},
            headers=_internal_headers(),
        )
    except httpx.HTTPError as error:
        return JSONResponse(
            status_code=502,
            content={"error": f"Control plane unreachable: {error}"},
        )

    if resolve_resp.status_code == 404:
        return JSONResponse(status_code=404, content={"error": f"Unknown host: {host}"})
    if resolve_resp.status_code != 200:
        return JSONResponse(
            status_code=502,
            content={"error": "Control plane route lookup failed"},
        )

    route = resolve_resp.json()
    env_id = str(route["environment_id"])
    desired_state = str(route["desired_state"])

    if route.get("tombstone") or desired_state == "deleted":
        return JSONResponse(
            status_code=404,
            content={"error": "Environment has been deleted and will not auto-wake"},
        )
    if desired_state == "stopped":
        return JSONResponse(
            status_code=503,
            content={"error": "Environment is explicitly stopped and will not auto-wake"},
        )

    wake_payload = route.get("wake")
    if isinstance(wake_payload, dict) and wake_payload.get("outcome") != "already_running":
        return _build_wake_pending_response(request, host, wake_payload)

    body = await request.body()
    if len(body) > MAX_REQUEST_BODY_BYTES:
        return JSONResponse(
            status_code=413,
            content={"error": "Request body exceeds wake gateway limit"},
        )

    upstream_url = f"{route['service_url']}/{full_path}"
    if request.url.query:
        upstream_url = f"{upstream_url}?{request.url.query}"

    await _update_activity(client, env_id, in_flight_delta=1, touch_activity=True)
    try:
        forwarded_headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in ("host", "content-length", "connection")
        }
        upstream_resp = await client.request(
            method=request.method,
            url=upstream_url,
            headers=forwarded_headers,
            content=body if body else None,
        )
    except httpx.HTTPError as error:
        return JSONResponse(
            status_code=502,
            content={"error": f"Upstream unreachable: {error}"},
        )
    finally:
        await _update_activity(client, env_id, in_flight_delta=-1, touch_activity=True)

    excluded = {"content-encoding", "transfer-encoding", "connection"}
    response_headers = {
        k: v for k, v in upstream_resp.headers.items() if k.lower() not in excluded
    }
    return Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        headers=response_headers,
    )
