"""Offline SSE checks with a simulated moving Kubernetes tail."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

from app.logs.pod_log_stream import stream_bounded_pod_logs_sse


def test_moving_tail_and_reconnect() -> None:
    async def collect(windows: list[list[str]], cursor: str = "") -> list[str]:
        provider = Mock()
        provider.read_pod_logs.side_effect = windows
        request = Mock(headers={"last-event-id": cursor})
        request.is_disconnected = AsyncMock(return_value=False)
        frames = []
        async for frame in stream_bounded_pod_logs_sse(
            request, provider=provider, namespace="test", pod_name="app",
            tail_lines=150, poll_interval_seconds=0,
        ):
            if frame.startswith(":"):
                if provider.read_pod_logs.call_count == len(windows):
                    break
            else:
                frames.append(frame)
        return frames

    lines = [f"stamp-{i} same message" for i in range(200)]
    frames = asyncio.run(collect([lines[:150], lines[1:151], lines[1:151], lines[49:199]]))
    assert [json.loads(f.split("data: ")[1])["line"] for f in frames] == lines[:199]
    cursor = frames[-1].splitlines()[0].removeprefix("id: ")
    resumed = asyncio.run(collect([lines[50:]], cursor))
    assert len(resumed) == 1 and lines[-1] in resumed[0]
    expired = asyncio.run(collect([lines[50:]], "expired"))
    assert expired[0].startswith("event: gap") and len(expired) == 151
