# Phase 2 networking · 26 December 2026

## What worked

The two Xindia applications communicated privately after a grant made in Chrome. The grant survived replacement of both pods. A browser on localhost reached the public API independently. The original external MongoDB and Redis credentials worked in direct, read-only connection tests from the deployed server pod. The running fixture still uses a local database with Redis disabled. No external writes or emails were needed.

| Live check | Observation |
| --- | --- |
| Dashboard on port 8080 | Signed in through Chrome. The Networking tab sent PUT /api/v1/environments/{id}/network to the dashboard origin. Traefik points that prefix at FastAPI. |
| Grant access | HTTP 200 queued. The checkbox remained selected on reload. The worker replaced the temporary rule with a namespace grant restricted to TCP port http. A new request from web to server health returned 200. |
| Revoke access | HTTP 200 queued. The checkbox remained clear after reload. The live policy contained only the three default rules. A new Node fetch failed with TypeError. |
| Restore access | The same Chrome flow restored the grant. The same request returned 200 again. |
| Redeploy | Submitted both immutable images through the deployment API. Server generation 7 and web generation 6 replaced both pods. Both became Ready. The policy retained the grant and the private health request returned 200. |
| Deployed website | Chrome opened Explore ideas. /api/web/ideas returned 200 with no page errors. The local database had no business ideas to show. |
| Public ingress | A temporary page at localhost port 3001 called the deployed server’s detailed health and opportunities endpoints. Both returned 200. The only 404 was the temporary page’s favicon. |
| Preview isolation | A temporary preview-labelled namespace ran an unprivileged probe with no app credentials. DNS resolved the same server Service. The TCP connection was refused. The test removed its namespace. This exercises network isolation independently of GitHub PR lifecycle. |
| External services | The replacement server pod used ndots=1. HTTPS to example.com returned 200, Atlas SRV returned three targets, MongoDB ping succeeded and Redis returned PONG. |

[Grant](phase2_evidence/phase2-on.png) · [Revocation](phase2_evidence/phase2-off.png) · [Local browser](phase2_evidence/local-site-to-server.png) · [Explore ideas](phase2_evidence/xindia-explore.png)

## Diagnosis and changes

The old policy admitted ingress traffic but excluded other application namespaces. The server now owns an explicit caller list. The API validates ownership, the worker applies access changes without restarting the app, and the reconciler checks the owned policy. See [ADR 006](decisions/006_private_application_links.md).

There was a separate DNS issue. With ndots=5, the inherited domain.name search suffix returned wildcard addresses for unrelated external hosts. TLS certificate verification failed. Absolute DNS lookups succeeded. The application pod template now prefers dotted external names first and the generated private URL includes a trailing DNS dot. The earlier Atlas selection failure and Redis refusal both cleared in the new pod.

## How to diagnose a failure

1. Resolve the internal name from the caller pod. A lookup failure points to DNS, namespace or Service name. Compare the absolute name when an unexpected address appears.
2. Check endpoints and the Service port. A refusal can mean a closed listener, no ready endpoints or a rejected connection. Check that the Service maps port 80 to the named HTTP container port.
3. Compare a new connection from an authorized caller with one from an unauthorized namespace. Inspect the destination policy and queued job. A timeout or refusal alone cannot identify a policy failure.
4. If TLS fails, verify the hostname, resolved address and certificate chain. Keep verification enabled. For Atlas check SRV discovery and a database ping separately. For Redis test a PING using the configured transport.
5. For browser-only failures check the public origin and CORS. Browser JavaScript cannot use cluster DNS.

## Remaining improvements

- Show whether a saved grant is pending, applied or failed directly in Networking. Today the operator must check Queue. Replace the per-project environment requests with a single list of eligible callers as project count grows.
- The dashboard image used in both clusters was built for port 8081. Check port-sensitive preview and Grafana links before using the secondary 8080 dashboard for those features.
- These checks cover fresh connections. Existing long-lived connections may survive revocation. Public ingress remains reachable and applications still need their own authentication.
- The diagnostics above are an operator procedure. There is no automated in-dashboard connectivity tester. Full application behavior with external data and email remains outside this test.

## Final installation checks

The main deployd-local installation on 8081 and the separate Xindia cluster on 8080 both reached Ready with backend network3 and dashboard links. The primary upgrade completed at revision 7 and the Xindia upgrade at revision 5. An overlapping Helm invocation returned an operation-in-progress error. Waiting for the active upgrade resolved it without rollback. These incremental upgrades used local image imports and Helm. Phase 1 separately exercised the full startup script.

The status script found the database, platform and monitoring ready. Both health checks returned 200. [Chrome on 8081](phase2_evidence/phase1-restored-8081.png) found phase1-fixture without page errors. On 8080 saving the existing grant returned 200 unchanged and persisted after refresh. Both running Xindia environments had fresh observations and empty drift summaries after reconciliation.

The focused suite ran from backend with `.venv/bin/python -m pytest -q tests/test_unit_core.py tests/test_env_import.py`. All 20 tests passed with one Starlette deprecation warning. Helm lint passed for the platform chart.

An in-memory comparison accepted a matching policy, detected a changed caller port and rejected missing ownership labels. A limited PATH startup check exited cleanly with `Missing docker` before any cluster action.

## Live automatic policy repair

The Xindia web environment began with `auto_repair_drift=false`, an empty drift summary, and an owned `isolate-environment` policy with three default ingress rules. Its labels identified GhostShip and the exact environment. Through the authenticated `/resources` endpoint, the test temporarily enabled automatic repair. The typed Kubernetes Python client then removed only the same-namespace ingress rule, narrowing the policy to two rules. A copy of the original policy spec is stored outside the repository at `/tmp/ghostship-browser-test/phase2-policy-original.json`.

The next reconciliation recorded `network_policy` as modified and enqueued a `network` repair job. The job succeeded, and a fresh typed-client read matched the saved original three-rule spec exactly. The test restored `auto_repair_drift=false`; the following database read showed no drift and a fresh observation. A final Chrome Networking check returned HTTP 200 for the unchanged grant and confirmed it persisted after reload. No other drift was present before the test, and no production access was broadened during it.
