"""Unit and local HTTP integration tests for examples/demo_http/app.py."""

from __future__ import annotations

import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import urlopen

from app import DemoAppConfig, build_request_handler, evaluate_readiness


def fetch_json(url: str) -> tuple[int, dict[str, object]]:
    try:
        with urlopen(url, timeout=3) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


class DemoHttpReadinessTest(unittest.TestCase):
    def test_evaluate_readiness_returns_false_when_fail_ready_enabled(self) -> None:
        config = DemoAppConfig(
            app_version="v3",
            port=8000,
            fail_ready=True,
            startup_delay_seconds=0.0,
            max_cpu_burn_ms=500,
            hostname="test-pod",
        )
        is_ready, reason = evaluate_readiness(config, started_at=10.0, now=100.0)
        self.assertFalse(is_ready)
        self.assertIn("FAIL_READY", reason)

    def test_evaluate_readiness_waits_for_startup_delay(self) -> None:
        config = DemoAppConfig(
            app_version="v2",
            port=8000,
            fail_ready=False,
            startup_delay_seconds=5.0,
            max_cpu_burn_ms=500,
            hostname="test-pod",
        )
        is_ready_early, _ = evaluate_readiness(config, started_at=10.0, now=12.0)
        is_ready_late, reason_late = evaluate_readiness(config, started_at=10.0, now=15.0)
        self.assertFalse(is_ready_early)
        self.assertTrue(is_ready_late)
        self.assertEqual(reason_late, "ready")


class DemoHttpServerTest(unittest.TestCase):
    def _start_ephemeral_server(
        self,
        *,
        version: str,
        fail_ready: bool = False,
    ) -> tuple[ThreadingHTTPServer, str]:
        config = DemoAppConfig(
            app_version=version,
            port=0,
            fail_ready=fail_ready,
            startup_delay_seconds=0.0,
            max_cpu_burn_ms=100,
            hostname="unit-test-pod",
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), build_request_handler(config, time.monotonic()))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        return server, f"http://127.0.0.1:{port}"

    def test_healthy_endpoints_return_expected_version(self) -> None:
        _, base_url = self._start_ephemeral_server(version="v1")

        status_health, payload_health = fetch_json(f"{base_url}/healthz")
        self.assertEqual(status_health, 200)
        self.assertEqual(payload_health["status"], "alive")

        status_ready, payload_ready = fetch_json(f"{base_url}/readyz")
        self.assertEqual(status_ready, 200)
        self.assertTrue(payload_ready["ready"])

        status_version, payload_version = fetch_json(f"{base_url}/version")
        self.assertEqual(status_version, 200)
        self.assertEqual(payload_version["version"], "v1")
        self.assertEqual(payload_version["pod"], "unit-test-pod")

    def test_broken_release_returns_503_on_readyz_while_alive(self) -> None:
        _, base_url = self._start_ephemeral_server(version="v3", fail_ready=True)

        status_health, _ = fetch_json(f"{base_url}/healthz")
        status_ready, payload_ready = fetch_json(f"{base_url}/readyz")
        self.assertEqual(status_health, 200)
        self.assertEqual(status_ready, 503)
        self.assertFalse(payload_ready["ready"])

    def test_cpu_endpoint_caps_burn_and_rejects_bad_input(self) -> None:
        _, base_url = self._start_ephemeral_server(version="v2")

        status_ok, payload_ok = fetch_json(f"{base_url}/cpu?ms=5000")
        self.assertEqual(status_ok, 200)
        self.assertEqual(payload_ok["burned_ms"], 100)

        status_bad, _ = fetch_json(f"{base_url}/cpu?ms=abc")
        self.assertEqual(status_bad, 400)


if __name__ == "__main__":
    unittest.main()

