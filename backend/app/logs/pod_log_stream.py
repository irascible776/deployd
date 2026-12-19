"""Bounded Kubernetes Pod log reader and SSE streamer with disconnect cleanup (F7)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Protocol

from fastapi import Request


class PodLogProvider(Protocol):
    def read_pod_logs(
        self,
        namespace: str,
        pod_name: str,
        *,
        container_name: str = "app",
        tail_lines: int = 200,
        previous: bool = False,
    ) -> list[str]: ...


def clamp_tail_lines(requested: int, default_lines: int = 200, max_lines: int = 1000) -> int:
    if requested <= 0:
        return default_lines
    return min(requested, max_lines)


def format_log_sse_frame(line_index: int, pod_name: str, line_text: str) -> str:
    payload = {"index": line_index, "pod": pod_name, "line": line_text}
    return f"id: {line_index}\nevent: log\ndata: {json.dumps(payload)}\n\n"


async def stream_bounded_pod_logs_sse(
    request: Request,
    *,
    provider: PodLogProvider,
    namespace: str,
    pod_name: str,
    container_name: str = "app",
    tail_lines: int = 200,
    previous: bool = False,
    max_stream_seconds: int = 60,
    poll_interval_seconds: float = 1.5,
) -> AsyncIterator[str]:
    """Emit bounded Pod log lines as SSE and stop promptly on client disconnect."""
    bounded_tail = clamp_tail_lines(tail_lines)
    sent_count = 0
    started_at = time.monotonic()

    while (time.monotonic() - started_at) < max_stream_seconds:
        if await request.is_disconnected():
            return

        lines = await asyncio.to_thread(
            provider.read_pod_logs,
            namespace,
            pod_name,
            container_name=container_name,
            tail_lines=bounded_tail,
            previous=previous,
        )

        # Emit only newly seen lines from the bounded tail snapshot.
        new_lines = lines[sent_count:] if sent_count < len(lines) else []
        for text in new_lines:
            sent_count += 1
            yield format_log_sse_frame(sent_count, pod_name, text)
            if await request.is_disconnected():
                return

        if previous:
            return

        yield ": keep-alive\n\n"
        await asyncio.sleep(poll_interval_seconds)
