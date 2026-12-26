# Phase 7 · local release reliability

The base commit was a4dd7c26a3fd9d95b3dd0d0ab00133e3ab91c9bf with uncommitted changes. The image IDs identify the builds actually run. These local results do not establish production availability.

## First run

The state6 worker image was sha256:b00e842f5be040e8d33b65100bb46e9f606db25550e39e45553bad04843db1ef. The app was localhost/phase7@sha256:b8f173f31cc6e7f1e3aa0fce99c383277cfa4c3ecf1d269bc8cf850a8956fdbe. Versions were runtime configuration changes on one digest. See [the fixture](../../examples/release_probe/readme_release_probe.md). The later expiry fixture added an optional readiness deadline and changed the digest to localhost/phase7@sha256:d1d9197d5b605f6663676f7d3a426f6c39703624caf8a6869c574eb20562ed6a.

Three k6 virtual users sampled the Traefik URL for about 175 seconds. All 1,911 checks returned HTTP 200 and an allowed body. The raw samples contain 74 v1, 1,543 v2 and 294 slow responses. The p95 was 77.49 ms. The harness interrupted the planned four-minute run after the slow fixture failed verification. See [k6](k6.txt), [samples](samples.json.gz), [release IDs](releases.txt) and [pod exits](pods.txt).

| Live action | Observed result |
| --- | --- |
| v1 → v2 | Both verified, body changed |
| Readiness 503, crash, OOM | Three automatic rollbacks, original v2 revision and body restored |
| Six-second delayed start, 22-second rollout budget | rollback_failed, slow briefly served, Chrome subsequently saw v2 and Degraded |
| Retry with 90 seconds | slow active, manual rollback returned the original v1 revision and body |

See [during rollout](browser-during.png), [failed verification](browser-after.png), [retry](browser-retry.png) and [manual recovery](retry.txt). HTTP availability alone would have missed the failed verification.

## Follow-up

With the release7 worker, an unready different digest again failed rollback verification against v1's 22-second deadline. [Namespace events](quota.txt) recorded quota rejection before the replacement was created. The old policy allowed three pods but CPU and memory for only two. The fix reserves resources for the existing pod, one surge and one draining pod. Longer overlapping shutdowns can still hit quota.

See [negative cases](negative.txt) for a crash without a predecessor and a separately verified target whose readiness expires. This disposable URL is excluded from the availability measurement.

The first deployment on the disposable site failed without an active revision. Expiring the verified release and then submitting an unready candidate left the environment degraded with rollback_failed. A fresh v1 missed the tight deadline. Retrying with 90 seconds restored v1. The deliberate errors and failed assertions remain in the logs.

[Build IDs](images.txt) are ordered release7 backend, quota7 backend, release7 dashboard. The focused test command from backend was ` .venv/bin/python -m pytest -q tests/test_unit_core.py tests/test_env_import.py tests/test_log_tail.py` (27 passed with 10 warnings). The frontend passed TypeScript validation and a production Next.js build.

## Final retest on Helm revision 14

The dashboard and worker ran on local k3d. One API login request [returned 502](upgrade_login.txt) immediately after deployment. A retry succeeded. Investigate ingress and API readiness during platform upgrades. This is separate from the hosted site's HTTP results.

The new release used a different digest and always failed readiness. With a 22-second rollout budget, the worker automatically restored the exact original v1 revision. Active and desired revisions matched, observed and desired generations matched, and the API rejected an unverified rollback with HTTP 409. Kubernetes charged all three pod slots during recovery. See [verification](verification.txt).

Two 55-second k6 runs overlapped because the first load generator kept running during the login retry. Both used three virtual users. All 626 [first samples](overlap_samples.json.gz) and 627 [retry samples](final_samples.json.gz) returned HTTP 200 and v1. The [retry summary](final_k6.txt) measured p95 of 30.09 ms. This is a short local smoke test under load. It cannot establish uninterrupted service between samples or performance at production scale.

[Final Chrome history](browser-final.png) showed Running and Release 11 rolled back. All six unverified rollback buttons were disabled and two verified alternatives were enabled. The [live site](live-final.png) returned v1.
