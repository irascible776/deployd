# Phase 3 runtime configuration live test

Date: 26 December 2026. Target: the local `deployd-local` k3d installation on port 8081. The test created only a disposable `phase3-runtime-*` project, using the [reproducible fixture](../examples/phase3_runtime/readme_phase3_runtime.md). The app ran as UID 10001 and used a generated dummy secret. No external repository, production secret, or paid service was involved.

| Check | Live result |
| --- | --- |
| Project public build arguments | The API saved `NEXT_PUBLIC_LABEL=blue`, then `green`. Locally built images returned the corresponding embedded public labels. |
| Runtime config | The running app returned `runtime-one`, then `runtime-two` after a redeploy. |
| Secret update | The API masked the dummy secret on write and list. The app reported only a digest, which matched each generated dummy value and changed after rotation. |
| Encrypted storage | The PostgreSQL `environment_variables` secret rows had null `plain_value` and nonnull `encrypted_value`. |
| Secret deletion | Version checked DELETE succeeded. After redeploy, the app reported no secret and the owned Kubernetes Secret had no dummy secret key. |
| Rollout | Blue, green, and post-deletion deployments reached `active`; the live ingress responses matched the requested runtime state. |
| Leak checks | Neither dummy secret appeared in the inspected API variable responses, pod logs, Docker image histories, or saved image archive bytes for either image. |
| Cleanup | Authenticated project DELETE returned 202. The disposable namespace subsequently returned Kubernetes HTTP 404. |

The local test used immutable manifest digest references imported to containerd. The prepared and executed harness passed. The local disk remained above the 7 GB free-space floor, at approximately 8 GB after the run.

This test did not create a GitHub PR preview, so it does not verify preview secret isolation. It also did not inspect every possible API response or historical log stream. The leak checks above are limited to the stated surfaces.
