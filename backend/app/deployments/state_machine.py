"""Single source of truth for allowed deployment attempt and environment lifecycle transitions."""

from __future__ import annotations

from app.errors import InvalidStateTransitionError

ALLOWED_DEPLOYMENT_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"validating", "cancelled", "superseded"}),
    "validating": frozenset({"rejected", "deploying", "superseded", "failed"}),
    "deploying": frozenset({"verifying", "failed", "superseded"}),
    "verifying": frozenset({"active", "failed", "superseded"}),
    "failed": frozenset({"rolling_back"}),
    "rolling_back": frozenset({"rolled_back", "rollback_failed"}),
    "active": frozenset({"superseded"}),
    "rejected": frozenset(),
    "cancelled": frozenset(),
    "superseded": frozenset(),
    "rolled_back": frozenset(),
    "rollback_failed": frozenset(),
}

TERMINAL_DEPLOYMENT_STATUSES: frozenset[str] = frozenset(
    {"rejected", "cancelled", "superseded", "rolled_back", "rollback_failed"}
)

VALID_ENVIRONMENT_OBSERVED_STATUSES: frozenset[str] = frozenset(
    {
        "pending",
        "running",
        "updating",
        "stopped",
        "sleeping",
        "waking",
        "degraded",
        "deleting",
        "deleted",
    }
)


def validate_deployment_transition(current_status: str, target_status: str) -> None:
    """Raise InvalidStateTransitionError unless current_status -> target_status is permitted."""
    if current_status == target_status:
        return

    allowed = ALLOWED_DEPLOYMENT_TRANSITIONS.get(current_status)
    if allowed is None or target_status not in allowed:
        raise InvalidStateTransitionError(current_status, target_status)


def can_start_automatic_rollback(
    current_status: str,
    previous_known_good_revision_id: object | None,
) -> bool:
    """Return True only when a failed deploy has a prior verified revision to restore."""
    return current_status == "failed" and previous_known_good_revision_id is not None

