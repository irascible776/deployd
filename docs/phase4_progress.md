# Phase 4 progress

The [two workflow templates](../examples/github_workflow/readme_github_workflow.md) separate build completion from verification. CI requires a repository test script. The notifier downloads the matching run attempt and reports its digest after successful completion. Source changes add the numeric repository ID to project creation, synchronize the production environment key on branch changes and reject mismatched run attempts, branches, disabled automatic deployments and conflicting callback results. A missing push intent now returns an explicit error.

Both YAML files parsed. The frontend typecheck and 23 focused backend tests passed. These checks do not prove delivery from GitHub. The cluster dashboard still runs Phase 3. The Phase 5 development server uses the same API. Private registry authentication and direct inbound delivery from GitHub remain open.

The local image import script successfully imported both phase3-runtime tags in one invocation and returned distinct manifest digests for blue and green.

## Live test on codex/deployd-live-4

The isolated branch in irascible776/deployd contains only a small HTTP fixture and a smoke workflow in addition to the original main branch. Hosted Actions built the image and pushed it to GHCR. A local test process relayed the signed push and authenticated result to the current FastAPI code using the primary cluster database. GitHub did not deliver those HTTP requests itself. The default branch and repository settings were untouched.

- [First build](https://github.com/irascible776/deployd/actions/runs/51912273573) succeeded. Duplicate callbacks returned the same deployment and job IDs. Kubernetes pulled the digest and rejected the named user because it could not verify a numeric non-root UID.
- [Second build](https://github.com/irascible776/deployd/actions/runs/51912460792) succeeded but had the same named user. It was skipped for deployment.
- [Intentionally invalid Dockerfile](https://github.com/irascible776/deployd/actions/runs/51912506931) failed during CI.
- [Numeric UID fix](https://github.com/irascible776/deployd/actions/runs/51912540336) succeeded with digest sha256:5f00a50c5f97ebbfaf713a385fa27582c1d564e7df91dc1130fb041bdb996658.

The corrected image reached 1/1 Ready. Deployd recorded desired and observed generation 5 and an active revision. Both the root URL and health endpoint returned HTTP 200. [Chrome captured deployd live v2](phase5_evidence/gh-live.png). A duplicate returned the original identifiers. Replaying the earlier successful build returned superseded and the URL continued to show v2. The broken CI run preceded this working release, so it did not demonstrate retention of an already healthy release.

The branch and GHCR fixture were retained for inspection. No direct inbound GitHub webhook or Actions notifier was configured. The local relay used the real run metadata and the current API source with the existing local queue and worker. The public package pull does not validate private registry credentials.

With v2 active, a bad callback token returned 401. Reporting success for the failed Dockerfile run returned 400 BUILD_NOT_TERMINALLY_SUCCESSFUL. The active generation stayed at 5, and Chrome showed HTTP 200. The relay and database port forward were stopped and temporary credentials removed.
