# M3 — GitHub CI/CD, Webhooks & Stale-Build Fencing

## Goal
Automate commit → test → Docker build → GHCR push → verified GhostShip deploy using **Option A** (authenticated workflow callback + GitHub API verification of terminal success). Ensure duplicate webhooks, out-of-order builds, and forged requests are handled safely.

## Concepts You'll Learn
- GitHub Actions workflows & GHCR immutable `@sha256` digests
- Webhook HMAC-SHA256 verification (`X-Hub-Signature-256`) & delivery deduplication (`X-GitHub-Delivery`)
- Canonical commit ordering with `desired_generation` (never commit SHA sorting or arrival time!)
- Trust boundaries (allowlisted repo, workflow path, branch; rejecting fork PRs)

## Suggested Modules
```text
backend/app/integrations/github/
  webhook_handler.py            # HMAC verify, delivery dedupe, update desired intent
  build_callback_handler.py     # Auth callback, GitHub API verify, enqueue deploy
  github_api_client.py          # Thin adapter (easy to fake in unit tests)
examples/github_workflow/
  ghostship.yml                 # Reusable/template Actions workflow
```

## Step-by-Step Checklist

### 1. Add DB tables / fields
- `webhook_events`: `delivery_id UNIQUE`, `repo_id`, `event_type`, `payload_hash`, `status`, `outcome`, `received_at`.
- `builds`: `repo_id`, `workflow_run_id`, `run_attempt`, `commit_sha`, `source_ref`, `pr_number`, `image_digest`, `status`, `run_url`, `UNIQUE(repo_id, workflow_run_id, run_attempt)`.

### 2. Create the trusted GitHub Actions workflow (`examples/github_workflow/ghostship.yml`)
- Trigger on `push` to configured branch (and `pull_request` later in `M8` — never `pull_request_target`!).
- Permissions: minimal (`contents: read`, `packages: write`).
- Steps:
  1. Checkout code & run tests.
  2. Build Docker image with Buildx and push to `ghcr.io/<owner>/<repo>`.
  3. Capture exact pushed `@sha256:...` digest from Buildx metadata/output.
  4. Send authenticated `POST /integrations/github/build-result` callback with `repository_id`, `workflow_run_id`, `run_attempt`, `workflow_path`, `ref`, `commit_sha`, `image_ref`, `status`.
- *Watch the timing edge case:* a callback sent inside a step happens while the overall run is still `in_progress`. Either verify all earlier required jobs/steps succeeded (and gate via a final `notify` job that depends on `test` + `build`), or re-check via GitHub API `workflow_run` terminal status before activating!

### 3. Implement `webhook_handler.py`
1. Read **raw** HTTP body bytes and verify HMAC-SHA256 in constant time (`hmac.compare_digest`).
2. Reject unknown `repository_id`, wrong event type, or disallowed ref.
3. Insert `X-GitHub-Delivery` into `webhook_events` (`UNIQUE`) — duplicate delivery returns `200` idempotently without re-running anything.
4. On `push`: update `desired_sha`, increment `desired_generation`, and record event.

### 4. Implement `build_callback_handler.py`
1. Verify per-project callback token (constant-time compare).
2. Validate `image_ref` matches project's allowlisted GHCR repo and includes `@sha256:`.
3. Call `github_api_client.py` to confirm run identity, workflow path, commit SHA, and success status.
4. Store `builds` row (`UNIQUE(repo_id, workflow_run_id, run_attempt)`).
5. Compare `commit_sha` & intent against `environments.desired_sha` / `desired_generation`:
   - If it matches current intent → atomically create `revision + deployment + job` (`202`).
   - If a newer push already moved `desired_generation` forward → record build as `superseded`, do **not** deploy!
6. Handle out-of-order arrival: if the callback arrives slightly before the `push` webhook, store the pending verified build and reconcile when intent catches up.

### 5. Local testing tip (without public IP)
You can test webhooks locally using `smee.io` or `cloudflared tunnel` pointed at FastAPI — or send signed fixtures via `pytest` first, then run 1 real GitHub repo push.

## Debugging Tips
- **Invalid HMAC signature:** always hash the **exact raw request body**, never `json.dumps(parsed_body)`.
- **Callback arrives for old commit after force-push:** confirm `desired_generation` incremented on force-push even if the SHA existed in history before.
- **GHCR pull fails in `k3d`:** either set the demo GHCR package to **Public**, or attach a read-only `imagePullSecret` scoped to that package.

## Acceptance Gate
- [ ] Pushing to a trusted test GitHub repo builds, publishes to GHCR, and automatically deploys the exact `@sha256` digest.
- [ ] Failed CI test produces **no** deployment.
- [ ] Duplicate `X-GitHub-Delivery` creates only one event / logical job.
- [ ] Invalid HMAC, unknown repo, or wrong workflow path is rejected (`401`/`403`) with zero DB/K8s side effects.
- [ ] Simulated slow old build finishing *after* a newer build is marked `superseded` and never becomes active.


Install both [workflow templates](../examples/github_workflow/readme_github_workflow.md). Test a successful push and check the original run ID and digest. A failing test must stop the push and a failed build must leave the active revision serving traffic.
