"""Explicit error types distinguishing transient retryable vs. permanent terminal failures."""

from __future__ import annotations


class GhostShipError(Exception):
    """Base error with a machine-readable code and explicit retryability flag."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class PermanentDeploymentError(GhostShipError):
    """Errors that will not succeed on blind retry (bad image, failed probe, quota denied)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code=code, message=message, retryable=False)


class TransientInfrastructureError(GhostShipError):
    """Temporary infrastructure errors (API timeout, network blip, lease contention)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code=code, message=message, retryable=True)


class StaleLeaseError(GhostShipError):
    """Raised when a worker's lease epoch or desired generation is no longer current."""

    def __init__(self, message: str) -> None:
        super().__init__(code="STALE_LEASE_OR_GENERATION", message=message, retryable=False)


class InvalidStateTransitionError(PermanentDeploymentError):
    """Raised when code tries to move a deployment or environment into an illegal state."""

    def __init__(self, current_state: str, target_state: str) -> None:
        super().__init__(
            code="INVALID_STATE_TRANSITION",
            message=f"Transition from '{current_state}' to '{target_state}' is not allowed",
        )

