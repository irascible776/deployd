"""Retry classification and capped exponential backoff with jitter."""

from __future__ import annotations

import random

from app.errors import GhostShipError


def should_retry_error(error: Exception, attempt: int, max_attempts: int) -> bool:
    """Only retry explicitly transient errors while retry budget remains."""
    if attempt >= max_attempts:
        return False
    if isinstance(error, GhostShipError):
        return error.retryable
    # Treat unexpected runtime exceptions conservatively as non-retryable after inspection
    # unless wrapped as TransientInfrastructureError at the adapter boundary.
    return False


def calculate_retry_backoff_seconds(
    attempt: int,
    *,
    base_seconds: float = 2.0,
    max_seconds: float = 30.0,
    rng: random.Random | None = None,
) -> float:
    """Compute exponential backoff with uniform jitter (injectable rng for tests)."""
    generator = rng or random.Random()
    exponent = max(0, attempt - 1)
    capped_delay = min(max_seconds, base_seconds * (2**exponent))
    jitter_multiplier = 0.5 + (generator.random() * 0.5)
    return round(capped_delay * jitter_multiplier, 3)

