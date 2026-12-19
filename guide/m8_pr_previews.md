# M8 — Automatic PR Preview Environments

## Goal
Automatically spin up an **isolated preview environment with its own URL, namespace, resource quota, and separate secrets** for every trusted same-repo Pull Request — and reliably clean it up on PR close without letting delayed builds resurrect it.

## Concepts You'll Learn
- Isolated ephemeral environments (namespace-per-PR)
- Closure **tombstones** & generation fencing against resurrection races
- Preview caps & resource budgeting
- Secret isolation (never leak production secrets into previews!)
- GitHub PR lifecycle (`opened`, `reopened`, `synchronize`, `closed`) & synthetic merge-commit SHA traps

## Step-by-Step Checklist

### 1. Extend GitHub workflow & webhook handler
- Accept `pull_request` events (`opened`, `reopened`, `synchronize`, `closed`).
- **Security rule:** accept **same-repository PRs only** — reject fork PRs by default! Never use `pull_request_target` to run untrusted code.
- Explicitly use the PR **head SHA** (`pull_request.head.sha`) — don't confuse it with GitHub's synthetic merge ref commit!
- Verify PR is still `open` and `head.sha` matches current head via `github_api_client.py` before deploying.

### 2. Enforce preview cap & isolated config
- Create environment with `kind = 'preview'`, `external_key = 'pr-<number>'`, deterministic namespace `gs-p<id>-pr-<number>`, hostname `<slug>-pr<number>.<domain>`.
- Enforce `preview_max_per_project = 2` (reject or queue cleanly with clear reason if exceeded).
- Apply strict CPU/RAM `ResourceQuota` and `NetworkPolicy`.
- **Never copy production secrets into a preview.** Use explicit preview-only variables/secret references.

### 3. Implement closure tombstone (resurrection protection!)
When `pull_request.closed` arrives:
1. Atomically set `desired_state = 'deleted'`, `tombstone = true`, and increment `desired_generation`.
2. Cancel any queued jobs for earlier generations.
3. Enqueue an idempotent cleanup job deleting the owned preview namespace & Ingress.
4. If an in-flight CI build finishes 2 minutes later for the closed PR's earlier generation → reject it because `tombstone == true` / generation is stale!
5. When `pull_request.reopened` arrives → clear tombstone, bump `desired_generation`, and start fresh.

### 4. Wire into UI & reconciler
- List active previews under the project detail view with distinct URLs, logs, and history.
- Reconciler catches any orphaned preview namespace whose DB row is tombstoned and finishes cleanup.

## Debugging Tips
- **PR shows old commit after push:** check you compared `pull_request.head.sha` (not the workflow's `GITHUB_SHA` merge commit).
- **Preview lingers after close:** inspect `environment_locks` and reconciler logs; confirm namespace carries GhostShip ownership labels.

## Acceptance Gate
- [ ] Two same-repo PRs get distinct URLs, namespaces, and zero shared production secrets.
- [ ] Opening a 3rd PR respects `preview_max_per_project = 2`.
- [ ] Updating a PR with a new commit activates only the latest head SHA.
- [ ] Closing a PR *while its CI build/deploy is running* cleans up resources and **never** resurrects on late callback.
- [ ] Reopening a closed PR cleanly provisions a new generation.

