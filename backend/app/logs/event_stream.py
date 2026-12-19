"""Durable deployment lifecycle events and SSE streaming with Last-Event-ID resume (F7)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.database import get_session_factory
from app.db.models import DeploymentEvent
from app.logging_config import redact_sensitive_mapping


def record_deployment_event(
    session: Session,
    *,
    environment_id: uuid.UUID,
    event_type: str,
    message: str,
    deployment_id: uuid.UUID | None = None,
    severity: str = "info",
    detail: dict[str, Any] | None = None,
    commit: bool = False,
) -> DeploymentEvent:
    """Append a sanitized lifecycle event with deterministic sequence per deployment."""
    next_seq = 1
    if deployment_id is not None:
        current_max = session.execute(
            select(func.max(DeploymentEvent.seq)).where(
                DeploymentEvent.deployment_id == deployment_id
            )
        ).scalar_one_or_none()
        next_seq = int(current_max or 0) + 1

    event = DeploymentEvent(
        deployment_id=deployment_id,
        environment_id=environment_id,
        seq=next_seq,
        severity=severity,
        event_type=event_type,
        message=message,
        detail=redact_sensitive_mapping(detail or {}),
    )
    session.add(event)
    if commit:
        session.commit()
    else:
        session.flush()
    return event


def format_sse_event_frame(event: DeploymentEvent) -> str:
    payload = {
        "id": event.id,
        "seq": event.seq,
        "deployment_id": str(event.deployment_id) if event.deployment_id else None,
        "environment_id": str(event.environment_id),
        "severity": event.severity,
        "event_type": event.event_type,
        "message": event.message,
        "detail": event.detail,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }
    return f"id: {event.id}\nevent: {event.event_type}\ndata: {json.dumps(payload)}\n\n"


def parse_last_event_id(raw_value: str | None) -> int:
    if not raw_value:
        return 0
    try:
        return max(0, int(raw_value.strip()))
    except ValueError:
        return 0


async def stream_deployment_events_sse(
    request: Request,
    *,
    deployment_id: uuid.UUID,
    last_event_id: int = 0,
    heartbeat_seconds: float = 10.0,
    max_stream_seconds: int = 300,
) -> AsyncIterator[str]:
    """Stream persisted deployment_events rows via SSE, resuming after last_event_id."""
    cursor = last_event_id
    started_at = time.monotonic()
    last_heartbeat = started_at
    session_factory = get_session_factory()

    while (time.monotonic() - started_at) < max_stream_seconds:
        if await request.is_disconnected():
            return

        with session_factory() as session:
            rows = (
                session.execute(
                    select(DeploymentEvent)
                    .where(
                        DeploymentEvent.deployment_id == deployment_id,
                        DeploymentEvent.id > cursor,
                    )
                    .order_by(DeploymentEvent.id.asc())
                    .limit(100)
                )
                .scalars()
                .all()
            )

        if rows:
            for row in rows:
                cursor = row.id
                yield format_sse_event_frame(row)
            last_heartbeat = time.monotonic()
        elif (time.monotonic() - last_heartbeat) >= heartbeat_seconds:
            yield ": keep-alive\n\n"
            last_heartbeat = time.monotonic()

        await asyncio.sleep(1.0)
