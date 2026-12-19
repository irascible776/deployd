"""Structured JSON logging and secret redaction helpers."""

from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

SENSITIVE_FIELD_MARKERS = (
    "secret",
    "password",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "master_key",
    "database_url",
)

CORRELATION_FIELDS = (
    "request_id",
    "job_id",
    "deployment_id",
    "environment_id",
    "generation",
    "worker_id",
    "lease_epoch",
    "error_code",
)


def redact_sensitive_mapping(data: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy with sensitive-looking keys masked for logs and events."""
    sanitized: dict[str, Any] = {}
    for key, value in data.items():
        lower_key = key.lower()
        if any(marker in lower_key for marker in SENSITIVE_FIELD_MARKERS):
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = redact_sensitive_mapping(value)
        else:
            sanitized[key] = value
    return sanitized


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in CORRELATION_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value

        extra_detail = getattr(record, "detail", None)
        if isinstance(extra_detail, dict):
            payload["detail"] = redact_sensitive_mapping(extra_detail)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


def configure_structured_logging(log_level: str = "INFO") -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level.upper())
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root_logger.handlers = [handler]

