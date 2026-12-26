# Remaining live checks

Date: 26 December 2026. Scope: the local `deployd-local` k3d cluster and its real PostgreSQL database. The Phase 4 hosted Actions release and callback results are in [phase4_progress.md](phase4_progress.md).

## Local fixture

A disposable `p4-local-*` project used the already public, immutable `deployd-smoke` image. The test created separate production and `pr-42` preview environments. It stored a generated dummy secret only in production. Both environments reached `running` on the real worker and k3d cluster; the preview URL returned HTTP 200. The production namespace contained the dummy key in `app-secrets`, while the preview namespace's `app-secrets` did not contain that key. The preview Deployment specification did not reference the production key. The API masked the production secret on read. The project was queued for deletion after the check.

The preview environment was inserted into PostgreSQL as a fixture, then deployed through the API. This verifies workload separation but not GitHub pull request event delivery or preview creation through a real webhook.

## External delivery and registry

Direct inbound GitHub webhook delivery and the hosted Actions notifier remain unverified. The local cluster exposes HTTP 8081 and HTTPS 8444 on loopback only; `api.ghostship.localtest.me` resolves locally. There is no public tunnel or reachable HTTPS endpoint for GitHub. The persistent local and cluster configuration has no `GITHUB_WEBHOOK_SECRET`, `GITHUB_CALLBACK_SECRET`, or `GITHUB_API_TOKEN` keys. A direct test would need a publicly reachable HTTPS API endpoint, a configured GitHub webhook, matching server and Actions secrets, and a GitHub API token where required. None were added for this check.

The successful GHCR pull used a public image. No `imagePullSecrets` reference or private registry pull credentials were found in the current platform manifests. A private GHCR test needs an authorized read-only package token, a namespace-scoped pull Secret, and a supported way to attach it to GhostShip workloads. No personal credentials were used.

## Local equivalents on 26 December

A temporary registry on loopback rejected anonymous requests with 401. A generated credential allowed a push. A non-root Kubernetes test pod using a namespace-scoped imagePullSecret and Always pull policy pulled the exact fixture digest and reached Running. The registry, temporary Docker config, namespace and test volume were removed. This exercised the kubelet and registry directly. The deployd application form still has no private registry credential binding. Private GHCR and direct hosted callback delivery remain external checks.

The Phase 5 Chrome lifecycle fixture deployed the same localhost/logfixture digest twice with different LABEL configuration. Both revisions became active, with generation 2 followed by 3. The second ConfigMap contained green. Manual rollback returned to the earlier revision at generation 4.
