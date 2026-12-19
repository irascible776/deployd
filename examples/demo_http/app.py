"""Minimal stateless HTTP fixture for testing GhostShip rollouts and recovery."""

from __future__ import annotations

import json
import os
import signal
import socket
import sys
import time
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


@dataclass(frozen=True)
class DemoAppConfig:
    app_version: str
    port: int
    fail_ready: bool
    startup_delay_seconds: float
    max_cpu_burn_ms: int
    hostname: str


def load_demo_app_config_from_env() -> DemoAppConfig:
    return DemoAppConfig(
        app_version=os.getenv("APP_VERSION", "v1"),
        port=int(os.getenv("PORT", "8000")),
        fail_ready=os.getenv("FAIL_READY", "false").lower() == "true",
        startup_delay_seconds=max(0.0, float(os.getenv("STARTUP_DELAY_SECONDS", "0"))),
        max_cpu_burn_ms=max(0, int(os.getenv("MAX_CPU_BURN_MS", "500"))),
        hostname=socket.gethostname(),
    )


def evaluate_readiness(config: DemoAppConfig, started_at: float, now: float) -> tuple[bool, str]:
    if config.fail_ready:
        return False, "FAIL_READY is enabled"

    elapsed_seconds = max(0.0, now - started_at)
    if elapsed_seconds < config.startup_delay_seconds:
        remaining = round(config.startup_delay_seconds - elapsed_seconds, 2)
        return False, f"Warming up ({remaining}s remaining)"

    return True, "ready"


def burn_cpu_for_milliseconds(requested_ms: int, max_ms: int) -> int:
    bounded_ms = max(0, min(requested_ms, max_ms))
    if bounded_ms == 0:
        return 0

    deadline = time.monotonic() + (bounded_ms / 1000.0)
    accumulator = 0
    while time.monotonic() < deadline:
        accumulator = (accumulator + 1) % 1_000_003
    return bounded_ms


def build_request_handler(config: DemoAppConfig, started_at: float) -> type[BaseHTTPRequestHandler]:
    class DemoRequestHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - required by BaseHTTPRequestHandler
            parsed_url = urlparse(self.path)
            path = parsed_url.path

            if path == "/healthz":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "alive",
                        "version": config.app_version,
                        "pod": config.hostname,
                    },
                )
                return

            if path == "/readyz":
                is_ready, reason = evaluate_readiness(config, started_at, time.monotonic())
                status_code = HTTPStatus.OK if is_ready else HTTPStatus.SERVICE_UNAVAILABLE
                self._send_json(
                    status_code,
                    {
                        "ready": is_ready,
                        "reason": reason,
                        "version": config.app_version,
                        "pod": config.hostname,
                    },
                )
                return

            if path in ("/", "/version"):
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "app": "ghostship-demo-http",
                        "version": config.app_version,
                        "pod": config.hostname,
                        "uptime_seconds": round(max(0.0, time.monotonic() - started_at), 2),
                    },
                )
                return

            if path == "/cpu":
                query = parse_qs(parsed_url.query)
                raw_ms = query.get("ms", ["50"])[0]
                try:
                    requested_ms = int(raw_ms)
                except ValueError:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "ms must be an integer"})
                    return

                burned_ms = burn_cpu_for_milliseconds(requested_ms, config.max_cpu_burn_ms)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "version": config.app_version,
                        "pod": config.hostname,
                        "burned_ms": burned_ms,
                    },
                )
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown path: {path}"})

        def log_message(self, format: str, *args: Any) -> None:
            sys.stdout.write(
                json.dumps(
                    {
                        "component": "demo_http",
                        "version": config.app_version,
                        "pod": config.hostname,
                        "message": format % args,
                    }
                )
                + "\n"
            )
            sys.stdout.flush()

        def _send_json(self, status_code: HTTPStatus, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return DemoRequestHandler


def run_demo_http_server() -> None:
    config = load_demo_app_config_from_env()
    started_at = time.monotonic()
    handler = build_request_handler(config, started_at)
    server = ThreadingHTTPServer(("0.0.0.0", config.port), handler)

    def handle_shutdown_signal(signum: int, _frame: Any) -> None:
        sys.stdout.write(
            json.dumps({"component": "demo_http", "event": "shutdown_requested", "signal": signum})
            + "\n"
        )
        sys.stdout.flush()
        # shutdown() must not block the signal handler thread.
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, handle_shutdown_signal)
    sys.stdout.write(
        json.dumps(
            {
                "component": "demo_http",
                "event": "server_started",
                "version": config.app_version,
                "port": config.port,
                "fail_ready": config.fail_ready,
                "startup_delay_seconds": config.startup_delay_seconds,
            }
        )
        + "\n"
    )
    sys.stdout.flush()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run_demo_http_server()

