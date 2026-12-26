# ADR 003 — GitHub Build Handoff (D09 Option A: Authenticated Callback + API Verification)

- **Status:** Accepted (19 December 2026)
- **Deciders:** Utkarsh (owner)

## Context
GitHub Actions runs CI (tests, Docker build, push to GHCR), while GhostShip workers run CD. A bare `workflow_run` completion webhook does not carry the exact pushed `@sha256` image digest, so GhostShip needs a trustworthy way to bind each deploy to an immutable digest and a terminal successful build.

## Decision
Use **Option A**:
1. Signed GitHub webhooks (`HMAC-SHA256` over raw body, deduplicated by `X-GitHub-Delivery`) update `desired_sha` and increment `desired_generation`.
2. An authenticated GitHub Actions callback (`POST /integrations/github/build-result`) reports the exact `@sha256` image digest along with `repository_id`, `workflow_run_id`, `run_attempt`, `workflow_path`, `ref`, and `commit_sha`.
3. Before making a build eligible to deploy, GhostShip verifies repository allowlist, workflow path, ref, commit SHA, and **terminal successful run status** via the GitHub API.
4. Only builds matching the current `desired_sha` and `desired_generation` activate; slower builds for older commits are recorded as `superseded`.

## Alternatives Considered
- **Option B (`workflow_run` webhook + download build artifact):** Viable, slightly heavier on GitHub API artifact zip handling.
- **GitHub App + OIDC attestation + Sigstore signing:** Deferred as future hardening once the core pipeline is proven.

## Consequences
- A callback arriving from an intermediate publish step cannot deploy before the overall workflow run succeeds.
- GitHub Actions runners never receive cluster-admin or direct Kubernetes credentials.
- Untrusted repositories and fork PRs (`pull_request_target` trap) are rejected by default.


The sample notifier runs on completion of the build workflow. Sending the callback inside the build would cause the terminal success check to reject it. The notifier reads the artifact for the original run attempt. The API verifies the original run identity and attempt and checks current intent before queueing a release.
