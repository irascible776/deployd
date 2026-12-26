"""Bounded Kubernetes Pod log reader and SSE streamer with disconnect cleanup (F7)."""

from __future__ import annotations

import asyncio
import hashlib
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


def format_log_sse_frame(line_index: str, pod_name: str, line_text: str) -> str:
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
    cursor = request.headers.get("last-event-id", "")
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

        # Kubernetes timestamps distinguish identical messages in a moving tail.
        # Look for the last delivered frame, even when the snapshot stays full.
        frames: list[tuple[str, str]] = []
        occurrences: dict[str, int] = {}
        start = 0
        for text in lines:
            digest = hashlib.sha256(f"{pod_name}:{previous}:{text}".encode()).hexdigest()
            occurrence = occurrences.get(digest, 0)
            occurrences[digest] = occurrence + 1
            frame_id = f"{digest}-{occurrence}"
            frames.append((frame_id, text))
            if frame_id == cursor:
                start = len(frames)
        if cursor and frames and not start:
            yield "event: gap\ndata: {}\n\n"
        for cursor, text in frames[start:]:
            yield format_log_sse_frame(cursor, pod_name, text)
            if await request.is_disconnected():
                return

        if previous:
            return

        yield ": keep-alive\n\n"
        await asyncio.sleep(poll_interval_seconds)
