"""GitHub webhook receiver: HMAC-SHA256 verification, delivery dedupe, push/PR intent tracking."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import GhostShipSettings
from app.db.models import Environment, Project, WebhookEvent
from app.deployments.deployment_service import count_active_preview_environments
from app.errors import PermanentDeploymentError
from app.jobs.job_queue import cancel_queued_jobs_for_older_generations, enqueue_job_idempotently
from app.logs.event_stream import record_deployment_event
from app.orchestrator.manifest_builder import (
    build_deterministic_hostname,
    build_deterministic_namespace_name,
)


def verify_github_hmac_signature(
    raw_body: bytes,
    signature_header: str | None,
    webhook_secret: str,
) -> bool:
    """Validate X-Hub-Signature-256 against the exact raw request bytes in constant time."""
    if not webhook_secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected_hex = hmac.new(
        webhook_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    provided_hex = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(provided_hex, expected_hex)


def process_github_webhook_event(
    session: Session,
    *,
    raw_body: bytes,
    payload: dict[str, Any],
    event_type: str,
    delivery_id: str | None,
    signature_header: str | None,
    settings: GhostShipSettings,
) -> dict[str, Any]:
    if not verify_github_hmac_signature(raw_body, signature_header, settings.github_webhook_secret):
        raise PermanentDeploymentError("INVALID_WEBHOOK_SIGNATURE", "Invalid GitHub HMAC signature")

    if not delivery_id:
        raise PermanentDeploymentError(
            "MISSING_DELIVERY_ID", "X-GitHub-Delivery header is required"
        )

    existing = session.execute(
        select(WebhookEvent).where(WebhookEvent.delivery_id == delivery_id)
    ).scalar_one_or_none()
    if existing is not None:
        return {"status": "duplicate", "delivery_id": delivery_id, "outcome": existing.outcome}

    repo_data = payload.get("repository") or {}
    repo_id = int(repo_data["id"]) if "id" in repo_data else None
    payload_hash = hashlib.sha256(raw_body).hexdigest()

    webhook_row = WebhookEvent(
        delivery_id=delivery_id,
        repo_id=repo_id,
        event_type=event_type,
        payload_hash=payload_hash,
        status="processing",
        outcome="",
    )
    session.add(webhook_row)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        return {"status": "duplicate", "delivery_id": delivery_id, "outcome": "already_recorded"}

    project = (
        session.execute(select(Project).where(Project.repo_id == repo_id)).scalar_one_or_none()
        if repo_id is not None
        else None
    )
    if project is None:
        webhook_row.status = "rejected"
        webhook_row.outcome = f"Unknown repository_id={repo_id}"
        session.commit()
        raise PermanentDeploymentError("UNKNOWN_REPOSITORY", webhook_row.outcome)

    if event_type == "push":
        outcome = _handle_push_event(session, project, payload)
    elif event_type == "pull_request":
        outcome = _handle_pull_request_event(session, project, payload, settings)
    else:
        outcome = f"Ignored unsupported event_type={event_type}"

    webhook_row.status = "processed"
    webhook_row.outcome = outcome
    session.commit()
    return {"status": "processed", "delivery_id": delivery_id, "outcome": outcome}


def _handle_push_event(session: Session, project: Project, payload: dict[str, Any]) -> str:
    ref = str(payload.get("ref", ""))
    expected_ref = f"refs/heads/{project.production_branch}"
    if ref != expected_ref:
        return f"Ignored push to ref '{ref}' (expected '{expected_ref}')"

    head_commit = str(payload.get("after", ""))
    if not head_commit or head_commit == "0" * 40:
        return "Ignored branch deletion or empty push"

    env = session.execute(
        select(Environment).where(
            Environment.project_id == project.id,
            Environment.kind == "production",
            Environment.external_key == project.production_branch,
        )
    ).scalar_one_or_none()
    if env is None:
        return "No production environment found for project"

    # Always increment desired_generation on push (even force-push to an older SHA).
    env.desired_sha = head_commit
    env.desired_generation += 1
    record_deployment_event(
        session,
        environment_id=env.id,
        event_type="github_push_received",
        message=f"Push updated desired_sha to {head_commit[:12]} (gen {env.desired_generation})",
        detail={"ref": ref, "commit_sha": head_commit, "forced": bool(payload.get("forced"))},
    )
    return f"Updated production intent to {head_commit[:12]} (gen {env.desired_generation})"


def _handle_pull_request_event(
    session: Session,
    project: Project,
    payload: dict[str, Any],
    settings: GhostShipSettings,
) -> str:
    if not project.pr_previews_enabled:
        return "PR previews are disabled for this project"

    action = str(payload.get("action", ""))
    pr_data = payload.get("pull_request") or {}
    pr_number = int(pr_data.get("number", 0))
    head_data = pr_data.get("head") or {}
    base_data = pr_data.get("base") or {}
    head_repo_id = (head_data.get("repo") or {}).get("id")
    base_repo_id = (base_data.get("repo") or {}).get("id")

    # Security boundary: reject fork PRs by default!
    if head_repo_id is None or base_repo_id is None or int(head_repo_id) != int(base_repo_id):
        raise PermanentDeploymentError(
            "FORK_PR_REJECTED",
            f"PR #{pr_number} comes from a fork repository and is rejected by default",
        )

    head_sha = str(head_data.get("sha", ""))
    external_key = f"pr-{pr_number}"
    env = session.execute(
        select(Environment).where(
            Environment.project_id == project.id,
            Environment.kind == "preview",
            Environment.external_key == external_key,
        )
    ).scalar_one_or_none()

    if action == "closed":
        if env is None:
            return f"PR #{pr_number} closed; no preview environment existed"
        # Closure tombstone prevents late CI builds from ever resurrecting this preview.
        env.tombstone = True
        env.desired_state = "deleted"
        env.observed_status = "deleting"
        env.desired_generation += 1
        cancel_queued_jobs_for_older_generations(
            session,
            environment_id=env.id,
            min_keep_generation=env.desired_generation,
            reason=f"PR #{pr_number} closed",
        )
        enqueue_job_idempotently(
            session,
            environment_id=env.id,
            job_type="delete",
            generation=env.desired_generation,
            priority=30,
            max_attempts=settings.job_max_attempts,
            idempotency_key=f"pr-close:{env.id}:g{env.desired_generation}",
            payload={"pr_number": pr_number, "reason": "pr_closed"},
        )
        record_deployment_event(
            session,
            environment_id=env.id,
            event_type="preview_tombstoned",
            message=f"PR #{pr_number} closed; tombstoned and queued cleanup",
        )
        return f"Tombstoned PR #{pr_number} and scheduled cleanup"

    if action not in ("opened", "reopened", "synchronize"):
        return f"Ignored PR action '{action}'"

    if env is None:
        active_count = count_active_preview_environments(session, project.id)
        if active_count >= settings.preview_max_per_project:
            raise PermanentDeploymentError(
                "PREVIEW_CAP_REACHED",
                f"Project already has {active_count} active previews (cap={settings.preview_max_per_project})",
            )
        import uuid

        env_id = uuid.uuid4()
        env = Environment(
            id=env_id,
            project_id=project.id,
            kind="preview",
            external_key=external_key,
            pr_number=pr_number,
            namespace=build_deterministic_namespace_name(
                project.slug, str(env_id), "preview", pr_number=pr_number
            ),
            hostname=build_deterministic_hostname(
                project.slug, settings.ghostship_base_domain, "preview", pr_number=pr_number
            ),
            desired_state="running",
            desired_sha=head_sha,
            desired_generation=1,
            observed_status="pending",
            cpu_request_millicores=settings.default_cpu_request_millicores,
            cpu_limit_millicores=settings.default_cpu_limit_millicores,
            memory_request_mib=settings.default_memory_request_mib,
            memory_limit_mib=settings.default_memory_limit_mib,
            desired_replicas=1,
        )
        session.add(env)
        session.flush()
    else:
        if action == "reopened" and env.tombstone:
            active_count = count_active_preview_environments(session, project.id)
            if active_count >= settings.preview_max_per_project:
                raise PermanentDeploymentError(
                    "PREVIEW_CAP_REACHED",
                    f"Cannot reopen PR #{pr_number}; preview cap ({settings.preview_max_per_project}) reached",
                )
            env.tombstone = False
            env.desired_state = "running"
            env.observed_status = "pending"
        env.desired_sha = head_sha
        env.desired_generation += 1

    record_deployment_event(
        session,
        environment_id=env.id,
        event_type="preview_intent_updated",
        message=f"PR #{pr_number} {action} -> head {head_sha[:12]} (gen {env.desired_generation})",
        detail={"pr_number": pr_number, "head_sha": head_sha},
    )
    return (
        f"Updated preview PR #{pr_number} intent to {head_sha[:12]} (gen {env.desired_generation})"
    )
