"""Option A build-result callback handler (ADR 003).

Verifies repo, workflow path, commit/ref, and terminal successful run status via GitHub API,
and enforces generation/tombstone checks so late or closed-PR builds never activate.
"""

from __future__ import annotations

import hmac
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import GhostShipSettings
from app.db.models import Build, Environment, Project
from app.deployments.deployment_service import enqueue_deployment_atomically
from app.errors import PermanentDeploymentError
from app.integrations.github.github_api_client import GitHubApiClient
from app.logs.event_stream import record_deployment_event
from app.orchestrator.manifest_builder import validate_image_digest_reference


def verify_callback_token(provided_token: str | None, expected_token: str) -> bool:
    if not provided_token or not expected_token:
        return False
    return hmac.compare_digest(provided_token, expected_token)


def process_verified_build_callback(
    session: Session,
    *,
    payload: dict[str, Any],
    callback_token: str | None,
    github_client: GitHubApiClient,
    settings: GhostShipSettings,
) -> dict[str, Any]:
    if not verify_callback_token(callback_token, settings.github_callback_secret):
        raise PermanentDeploymentError("INVALID_CALLBACK_TOKEN", "Invalid build callback token")

    repo_id = int(payload["repository_id"])
    workflow_run_id = int(payload["workflow_run_id"])
    run_attempt = int(payload.get("run_attempt", 1))
    workflow_path = str(payload.get("workflow_path", ""))
    source_ref = str(payload.get("ref", ""))
    commit_sha = str(payload.get("commit_sha", ""))
    image_ref = str(payload.get("image_ref", ""))
    pr_number = int(payload["pr_number"]) if payload.get("pr_number") is not None else None
    reported_status = str(payload.get("status", ""))

    if reported_status != "success":
        return {"status": "ignored", "reason": f"Build reported status '{reported_status}'"}

    project = session.execute(
        select(Project).where(Project.repo_id == repo_id)
    ).scalar_one_or_none()
    if project is None or not project.repo_full_name:
        raise PermanentDeploymentError(
            "UNKNOWN_REPOSITORY", f"Repository id={repo_id} not registered"
        )

    if workflow_path != project.allowed_workflow_path:
        raise PermanentDeploymentError(
            "DISALLOWED_WORKFLOW",
            f"Workflow '{workflow_path}' does not match allowed '{project.allowed_workflow_path}'",
        )

    validated_image = validate_image_digest_reference(image_ref, settings.allowed_registry_prefixes)
    if not validated_image.startswith(project.allowed_image_prefix):
        raise PermanentDeploymentError(
            "IMAGE_PREFIX_MISMATCH",
            f"Image '{validated_image}' is outside project prefix '{project.allowed_image_prefix}'",
        )

    # Authoritative check against GitHub API: must be completed + success and match commit/path.
    repo_name = project.repo_full_name
    session.commit()
    run = github_client.fetch_workflow_run(repo_name, workflow_run_id)
    if run.run_id != workflow_run_id or run.run_attempt != run_attempt:
        raise PermanentDeploymentError("RUN_MISMATCH", "GitHub run or attempt mismatch")
    if pr_number is None and source_ref != f"refs/heads/{run.head_branch}":
        raise PermanentDeploymentError("DISALLOWED_REF", "GitHub run branch mismatch")
    pr = github_client.fetch_pull_request(repo_name, pr_number) if pr_number is not None else None
    session.refresh(project, with_for_update=True)
    if project.repo_id != repo_id or project.repo_full_name != repo_name:
        raise PermanentDeploymentError("UNKNOWN_REPOSITORY", "Repository changed during verification")
    if pr_number is None and not project.auto_deploy:
        return {"status": "ignored", "reason": "Automatic deployment disabled"}
    if run.repository_id != repo_id:
        raise PermanentDeploymentError("REPO_ID_MISMATCH", "GitHub run repository_id mismatch")
    if run.path != project.allowed_workflow_path:
        raise PermanentDeploymentError(
            "WORKFLOW_PATH_MISMATCH", "GitHub run workflow path mismatch"
        )
    if run.status != "completed" or run.conclusion != "success":
        raise PermanentDeploymentError(
            "BUILD_NOT_TERMINALLY_SUCCESSFUL",
            f"Workflow run {workflow_run_id} is not completed/success (status={run.status}, conclusion={run.conclusion})",
        )
    if run.head_sha != commit_sha:
        raise PermanentDeploymentError(
            "COMMIT_SHA_MISMATCH", "Callback commit_sha differs from GitHub run"
        )

    # Deduplicate build row by (repo_id, workflow_run_id, run_attempt).
    build = session.execute(
        select(Build).where(
            Build.repo_id == repo_id,
            Build.workflow_run_id == workflow_run_id,
            Build.run_attempt == run_attempt,
        )
    ).scalar_one_or_none()
    if build is not None and (
        build.image_ref != validated_image or build.commit_sha != commit_sha
        or build.source_ref != source_ref or build.pr_number != pr_number
    ):
        raise PermanentDeploymentError("BUILD_RESULT_CONFLICT", "Run already has a different result")
    if build is None:
        build = Build(
            project_id=project.id,
            repo_id=repo_id,
            workflow_run_id=workflow_run_id,
            run_attempt=run_attempt,
            workflow_path=workflow_path,
            source_ref=source_ref,
            commit_sha=commit_sha,
            pr_number=pr_number,
            image_ref=validated_image,
            status="verified",
            run_url=run.html_url,
        )
        session.add(build)
        session.flush()

    # Resolve target environment (production vs PR preview).
    if pr_number is not None:
        if not project.pr_previews_enabled or pr is None or pr.number != pr_number:
            raise PermanentDeploymentError("DISALLOWED_REF", "Preview disabled or PR mismatch")
        if pr.head_repo_id != pr.base_repo_id:
            build.status = "rejected"
            session.commit()
            raise PermanentDeploymentError("FORK_PR_REJECTED", "Fork PR builds are rejected")
        env = session.execute(
            select(Environment).with_for_update().where(
                Environment.project_id == project.id,
                Environment.kind == "preview",
                Environment.external_key == f"pr-{pr_number}",
            )
        ).scalar_one_or_none()
        if env is None or env.tombstone or pr.state != "open":
            build.status = "superseded"
            session.commit()
            return {"status": "superseded", "reason": f"PR #{pr_number} is closed or tombstoned"}
        if pr.head_sha != commit_sha or (env.desired_sha and env.desired_sha != commit_sha):
            build.status = "superseded"
            record_deployment_event(
                session,
                environment_id=env.id,
                event_type="stale_build_superseded",
                message=f"Superseded late PR #{pr_number} build for {commit_sha[:12]}",
            )
            session.commit()
            return {"status": "superseded", "reason": "Older PR commit superseded by newer head"}
    else:
        expected_ref = f"refs/heads/{project.production_branch}"
        if source_ref != expected_ref:
            build.status = "rejected"
            session.commit()
            raise PermanentDeploymentError(
                "DISALLOWED_REF", f"Ref '{source_ref}' does not match '{expected_ref}'"
            )
        env = session.execute(
            select(Environment).with_for_update().where(
                Environment.project_id == project.id,
                Environment.kind == "production",
                Environment.external_key == project.production_branch,
            )
        ).scalar_one_or_none()
        if env is None:
            raise PermanentDeploymentError("ENV_NOT_FOUND", "Production environment not found")

        # Stale-build fencing: never let an older commit overwrite newer desired_sha!
        if not env.desired_sha:
            session.rollback()
            raise PermanentDeploymentError("NO_PUSH_INTENT", "Wait for the matching push webhook")
        if env.desired_sha != commit_sha:
            build.status = "superseded"
            record_deployment_event(
                session,
                environment_id=env.id,
                event_type="stale_build_superseded",
                message=(
                    f"Build for {commit_sha[:12]} arrived after newer intent "
                    f"{env.desired_sha[:12]}; marked superseded"
                ),
            )
            session.commit()
            return {"status": "superseded", "reason": "Stale build for older commit"}

    idempotency_key = f"ci-build:{env.id}:run-{workflow_run_id}:attempt-{run_attempt}"
    deployment, job, created = enqueue_deployment_atomically(
        session,
        project=project,
        env=env,
        image_ref=validated_image,
        settings=settings,
        cause="ci_build",
        actor=f"github-actions:{workflow_run_id}",
        idempotency_key=idempotency_key,
        commit_sha=commit_sha,
        build_id=build.id,
    )
    return {
        "status": "queued" if created else "duplicate",
        "build_id": str(build.id),
        "deployment_id": str(deployment.id),
        "job_id": str(job.id),
        "generation": deployment.generation,
    }
