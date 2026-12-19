"""Thin GitHub REST API adapter for verifying CI runs and PR head state (ADR 003)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.errors import PermanentDeploymentError, TransientInfrastructureError


@dataclass(frozen=True)
class VerifiedWorkflowRun:
    run_id: int
    run_attempt: int
    repository_id: int
    path: str
    head_sha: str
    head_branch: str | None
    status: str  # e.g. 'completed', 'in_progress'
    conclusion: str | None  # e.g. 'success', 'failure'
    html_url: str


@dataclass(frozen=True)
class VerifiedPullRequest:
    number: int
    state: str  # 'open' | 'closed'
    head_sha: str
    head_repo_id: int | None
    base_repo_id: int | None


class GitHubApiClient:
    def __init__(
        self,
        *,
        base_url: str = "https://api.github.com",
        api_token: str = "",
        timeout_seconds: float = 10.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        return headers

    def fetch_workflow_run(
        self,
        repo_full_name: str,
        workflow_run_id: int,
    ) -> VerifiedWorkflowRun:
        url = f"{self.base_url}/repos/{repo_full_name}/actions/runs/{workflow_run_id}"
        try:
            response = httpx.get(url, headers=self._headers(), timeout=self.timeout_seconds)
        except httpx.HTTPError as error:
            raise TransientInfrastructureError(
                "GITHUB_API_UNREACHABLE", f"Failed to reach GitHub API: {error}"
            ) from error

        if response.status_code == 429 or response.status_code >= 500:
            raise TransientInfrastructureError(
                f"GITHUB_API_{response.status_code}",
                f"GitHub API returned temporary error {response.status_code}",
            )
        if response.status_code != 200:
            raise PermanentDeploymentError(
                "GITHUB_RUN_NOT_FOUND",
                f"GitHub workflow run {workflow_run_id} could not be verified ({response.status_code})",
            )

        data = response.json()
        return VerifiedWorkflowRun(
            run_id=int(data["id"]),
            run_attempt=int(data.get("run_attempt", 1)),
            repository_id=int(data["repository"]["id"]),
            path=str(data.get("path", "")),
            head_sha=str(data.get("head_sha", "")),
            head_branch=data.get("head_branch"),
            status=str(data.get("status", "")),
            conclusion=data.get("conclusion"),
            html_url=str(data.get("html_url", "")),
        )

    def fetch_pull_request(
        self,
        repo_full_name: str,
        pr_number: int,
    ) -> VerifiedPullRequest:
        url = f"{self.base_url}/repos/{repo_full_name}/pulls/{pr_number}"
        try:
            response = httpx.get(url, headers=self._headers(), timeout=self.timeout_seconds)
        except httpx.HTTPError as error:
            raise TransientInfrastructureError(
                "GITHUB_API_UNREACHABLE", f"Failed to reach GitHub API: {error}"
            ) from error

        if response.status_code == 429 or response.status_code >= 500:
            raise TransientInfrastructureError(
                f"GITHUB_API_{response.status_code}",
                f"GitHub API returned temporary error {response.status_code}",
            )
        if response.status_code != 200:
            raise PermanentDeploymentError(
                "GITHUB_PR_NOT_FOUND",
                f"Pull request #{pr_number} could not be verified ({response.status_code})",
            )

        data = response.json()
        head_repo = data.get("head", {}).get("repo") or {}
        base_repo = data.get("base", {}).get("repo") or {}
        return VerifiedPullRequest(
            number=int(data["number"]),
            state=str(data.get("state", "")),
            head_sha=str(data["head"]["sha"]),
            head_repo_id=int(head_repo["id"]) if "id" in head_repo else None,
            base_repo_id=int(base_repo["id"]) if "id" in base_repo else None,
        )

