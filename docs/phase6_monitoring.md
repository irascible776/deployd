# Phase 6 monitoring check

Checked on `k3d-deployd-local` on 2026-12-26. These are local observations, not performance claims.

## Changes

- Expanded `infra/observability/ghostship_dashboard.json` with worker/API scrape health, queue claims and retries, workload desired and available replicas, pod restarts, node allocatable CPU and memory, Traefik error share and entrypoint latency, and dead letters.
- Corrected the traffic panel title: the original second series was 5xx requests per second, not a ratio. The new error-share panel computes the ratio separately.
- Kept empty series as Grafana no-data. A missing event metric must not appear as a measured zero.
- `scripts/start_local.sh` already recreates `ghostship-dashboard-json` from the repository file on each start, so the dashboard change persists on the next local start.

## Live checks

- Isolated kubeconfig: `k3d kubeconfig get deployd-local > /tmp/metrics6.kubeconfig`; every `kubectl` command used that file. The default context was `k3d-ghostship` and was not changed.
- Scaled `ghostship-worker` from one replica to zero, then back to one. `kubectl rollout status` succeeded. Prometheus briefly recorded `up{job="ghostship-worker"}=0`, then returned to `1`. Direct `/metrics` from the Prometheus pod succeeded after restore.
- Prometheus targets for API, worker, kube-state-metrics, cAdvisor, and Traefik all reported healthy after restore.
- Queried every dashboard PromQL expression through the live Prometheus API. CPU, memory, capacity, traffic, latency, restarts, replicas, jobs and scrape health returned series. No rollback, dead-letter or 5xx series was present during this check; those panels correctly remained no-data.
- Applied the dashboard ConfigMap and restarted Grafana. The rollout succeeded. Grafana API returned the provisioned dashboard with 18 panels, ending in “Worker dead letters”. The Grafana internal dashboard version reset to 1 with its ephemeral database; panel content confirms the new JSON loaded.

## Remaining Phase 6 scope

Direct SSE tail/reconnect, over-150-line generation, pod log restart behavior, controlled 500 traffic, and browser frame verification were not part of this monitoring-only check. Error traffic must be generated and compared with Prometheus before the error-share panel can be accepted as observed. The local standalone Grafana installation uses an ephemeral database and a local demo password; production access and storage need separate review.

## Follow-up checks on dashboard revision 11

A local non-root HTTP fixture generated 180 lines. Real Chrome showed the latest 150 and then line 181 after the window filled. A second pass displayed 150 of 361, followed by the next distinct line. Filtering by Error and searching for sample produced the expected downloaded text. Copy succeeded. Pause and resume displayed both distinct sample messages once each. The deployment stream delivered deployment_active. After a deliberate container crash, Previous crash contained the restart marker and the pod returned to Ready.

For a controlled request batch, the test read the fixture's Traefik service counters directly through Prometheus, sent 10 requests to /fail and 20 to /readyz, and waited for scraping. HTTP 500 rose from 10 to 20 and HTTP 200 from 21 to 41. Both deltas matched the sent requests. [Chrome log evidence](phase5_evidence/logs6.png).

The build tab links to GitHub Actions for full logs. It does not stream raw GitHub logs into the dashboard. The offline suite passed 24 tests, including moving tails, a reconnect cursor and an expired cursor. The live pause/resume check exercises a new stream and client deduplication.

After the fixture restarted, a direct HTTP SSE client saved the ID of sample 1 and opened a fresh connection with Last-Event-ID after generating sample 2. The first returned line was sample 2. No duplicate sample 1 appeared.

## Operational caveat

The node garbage collected an unused imported test image after the fixture was removed. Reusing that local digest subsequently yielded ImagePullBackOff. Local imports must be repeated when the node cache is cleared. A registry-backed image is preferable for repeated tests.
