# GhostShip | Verification, failure tests and performance benchmarks

**Status:** No GhostShip measurements at handoff. All target numbers and scenarios below are proposed. Results must reflect the actual finished implementation and test environment.

## 1. Test strategy

Build a small stateless HTTP test app with /healthz, /readyz, /version and a predictable request endpoint. Provide a healthy v1 and v2, a broken readiness version, slow-start mode, and controllable CPU/memory workload. Give tests independent project names, namespaces and DB fixtures. Mock external services in unit tests; validate real effects in PostgreSQL and a local K3s/k3d cluster. Keep cloud smoke tests optional/authorised. Do not induce failures in the owner's live portfolio applications.

- Unit: validate domain, repo and image policies; allowed states; generation ordering; retry classification and backoff; desired-vs-actual comparison; capacity arithmetic; hostname/labels; Git event parsing; inactivity policy.
- Integration: real PostgreSQL transactions and worker races, GitHub API/registry contracts against fixture or scoped repo, real Kubernetes resource create/update/delete/health.
- End-to-end: developer path from registration or commit to URL, release history, rollback, monitoring and UI.
- Failure: controlled process termination, timeout, stale build and invalid resources.
- Performance: k6 for HTTP, queue/load drivers for deployment concurrency, Prometheus metrics for resource usage. Capture client-side observations as well as control plane timing.

## 2. Acceptance matrix

| ID | Scenario | Expected behaviour / evidence |
|---|---|---|
| T01 | Register trusted image and deploy on fresh cluster | Durable 202 + job; Deployment, Service and Ingress owned by correct environment; URL returns version |
| T02 | Invalid image/ref/port, unauthorised project | Clear rejection; no unwanted Kubernetes resources |
| T03 | Git push and successful CI build | Verified commit and image digest in build record; healthy version on URL; GitHub run link |
| T04 | Failed CI test or image publish | No deployment of failed build; reason visible |
| T05 | Duplicate signed webhook (same delivery ID) | One durable delivery/logical operation |
| T06 | Different delivery IDs for same build | One intended production deployment under idempotency policy |
| T07 | Invalid HMAC, unknown repository, disallowed workflow/ref, fork PR | Reject; no jobs or secret leakage |
| T08 | Two workers claim jobs concurrently | One claim per job lease; no duplicate intended effects; independent environments can overlap |
| T09 | Two releases for same environment | Serialize mutations; current intent wins; history records superseded attempt |
| T10 | Slow old build finishes after newer build | Old build may be recorded but cannot activate over current desired head |
| T11 | Worker terminated before Kubernetes apply | Lease expiry and bounded requeue; final outcome visible |
| T12 | Worker dies after apply before DB update | Restart/reconcile matching resources; no duplicate live deployment or false active status |
| T13 | Stale worker resumes after lease expiry | Conditional DB completion rejected; no blind stale Kubernetes mutation; residual race tested and reconciled |
| T14 | Temporary registry/API timeout | Observe possible successful write, retry safely with cap/backoff |
| T15 | Healthy v1→v2 rolling update under load | Record exact version transitions, request success rate, P95 and downtime if any |
| T16 | Broken v2 fails readiness with v1 running | Decide and initiate rollback, verify restored v1, record failure and recovery; load test availability |
| T17 | First app version fails | Mark failed without inventing a previous version |
| T18 | Rollback also fails | Explicit rollback-failed/degraded state, diagnostic information, no claim of success |
| T19 | Manual rollback and restart | New auditable operation; expected digest and config; stop/wake policy preserved |
| T20 | Worker/API/DB restart | Persisted jobs/revisions survive; healthy app continues serving when possible; observation stale if dependency unavailable |
| T21 | Kubernetes resources deleted or manually modified | Detect missing/managed field drift and repair if policy allows; do not delete unknown foreign resources |
| T22 | Capacity exhausted/namespace quota reached | Conservative rejection or visible pending reason, no endless operation |
| T23 | Two previews opened | Unique route and namespace; no shared production secrets; max preview cap enforced |
| T24 | PR updated with new head | Only current verified image activates |
| T25 | PR closes while CI build/deploy runs | Cleanup of owned resources and route; no late resurrection |
| T26 | PR reopen | New valid intent/generation; previous tombstone cannot block authorised reopen indefinitely |
| T27 | Idle eligible app | Fresh traffic inactivity causes scale to zero; memory reduction observable |
| T28 | 100 requests hit sleeping app | One logical wake job and one coordinated scale operation; callers bounded while waking; ready endpoint returns expected version |
| T29 | Request arrives as app falls asleep | Sleep/wake race resolves to valid running/waking state without lost intent |
| T30 | Manually stopped/deleted or ineligible app requested | No auto-wake; appropriate response |
| T31 | Active long connection or stale metrics | Do not hibernate; supported restrictions documented |
| T32 | Wake failure or lease expiry | Visible error, retry policy, no duplicate wake explosion |
| T33 | CPU load with HPA enabled | Scale up/down with expected bounds and metrics; reconcile doesn't fight HPA |
| T34 | Mixed HPA and Ghost Mode config | Reject/explicitly require one policy |
| T35 | SSE disconnect/reconnect | Stable event ordering/resume, bounded stream, no leaked tasks; pod log history caveat |
| T36 | Security boundaries | Test owner permission, workload restrictions, network access, redaction, scoped deletion and preview secret separation |
| T37 | Clean infrastructure provisioning | Terraform plan reviewed, bootstrap repeatable, workloads healthy; no cloud test claim without actual cloud result |
| T38 | Teardown | Confirm only authorised demo resources removed, verify residual volumes/IPs/snapshots and credentials handled |
| T39 | Runbook/monitoring | Induce bounded test failure, locate cause in events/logs/metrics, recover and confirm |

## 3. Benchmark goals and definitions

The initial CV discussion contained three placeholder targets. They are useful as experimental hypotheses, not measured accomplishments.

| Proposed target | Defensible definition | Notes |
|---|---|---|
| 70% lower manual deployment time | Reduction in hands-on operator time for equivalent repeated deployments using manual vs GhostShip workflow | Track hands-on time separately from total elapsed CI/build/deploy time. Include setup separately |
| Under 30 s rollback recovery | Time from automated rollback decision to verified known-good version serving via URL | Cold image pulls, capacity and health-probe policy can exceed this; also record failure-to-decision and total failure-to-recovery |
| 60% lower idle workload memory | Relative decrease in idle app container/pod memory working set after scale-to-zero, measured consistently | Compare same workload and interval. Platform, gateway and K3s overhead remain; no EC2 bill claim |

Formulas:

- Manual effort reduction % = 100 × (manual hands-on seconds − automated hands-on seconds) / manual hands-on seconds.
- Rollback duration = verified restored release time − rollback decision time.
- Total incident recovery = verified restored service time − observed failure start.
- Idle app memory reduction % = 100 × (baseline app RAM − sleeping app RAM) / baseline app RAM.

Also capture:
- Deployment latency from accepted verified build/job submission to application healthy through hostname. Separate queue wait, apply/pull/start, probe/verification.
- Build-to-live time from Git push timestamp to healthy deployment; distinguish build duration (CI), registry pull and deployment execution.
- Rolling update request availability = successful expected responses / total requests over fixed test window. Track errors, timeouts and longest outage.
- Cold-start latency from initial request to first expected successful app response (use retry UX), plus wake decision→ready; clearly distinguish clients receiving 503 wake response from served application responses.
- Memory savings in absolute MiB and percentage; separate app-only vs total host consumption.
- Concurrent deployment throughput, queue wait P50/P95/P99, peak concurrency, rejected jobs, control plane latency.
- PR preview provisioning latency (eligible build to ready URL) and cleanup latency after PR close.
- Crash recovery time (worker termination → correct state and ready app) and number of retry attempts.
- Duplicate events prevented (number submitted vs distinct logical jobs/active revisions).
- HPA response latency, replica count, throughput and P95/error rates before and after scaling.
- Mean time to detect/recover across multiple controlled faults if enough samples.

## 4. Experimental protocols

### B01: Manual vs automated deployment

Pick the same app/repo and target cluster. Baseline manual workflow: check out/change commit, run tests, build/publish same style of image, apply the same Deployment/Service/Ingress config, wait for readiness, verify URL. Define whether domain and cluster already exist for both methods. Use the identical starting state; separate first-time install/setup effort from routine updates. Use a stopwatch/activity log for actual operator interaction; capture end-to-end wall time independently. Run repeated trials (suggest 5–10 each if time permits) and distinguish cold builds from warm-cache deploys. Use median and range or P95 if enough samples. A shorter hands-on time can coexist with longer total CI time.

### B02: Update availability and rollback

Deploy healthy v1. Start a continuous k6 load of known rate (begin low enough not to saturate the node). Record per-request code, latency, version and timestamp. Roll out healthy v2, then an intentionally unhealthy v3. Verify health timeout, rollback decision, actual version and route. Record availability, P95, time of detected failure, decision, and first stable period returning known-good version. Repeat for cached versus uncached images if relevant. Define rollback successful only after expected correct version returns and readiness remains stable. "Under 30 seconds" is a target and may not hold for all configurations. Capture failure/rollback-failed cases transparently.

### B03: Idle memory and wake-up

Deploy an opt-in stateless app, warm it, then stop test traffic. Measure baseline app container working set across a fixed steady idle interval and note sampling frequency. Configure a shorter demo idle threshold (e.g. 60 seconds) and allow scale-to-zero; confirm no app pods remain. Measure same interval and aggregate scope. If metrics disappear on deleted Pods, verify zero live workload and use host/app memory metrics consistently; absence of a series alone is not a valid measurement. Quantify wake-gateway/platform overhead and total host memory separately. Trigger one request, then a batch of 100 concurrent requests; capture distinct logical wake jobs and actual readiness time. Verify non-idempotent requests are not replayed silently.

### B04: Concurrent workers and ordering

Submit known unique deployment operations across distinct environments plus duplicate webhook deliveries, competing releases for the same environment, and stale builds. Test 1 and multiple worker processes within machine capacity. Assert one accepted logical operation per key, no stale activation, correct release histories and bounded queue size. Record successful jobs/s, time-in-queue, worker CPU, DB contention, retries and actual cluster capacity. Use a realistic workload (image pull/start vs preloaded image) and separately test the queue mechanism without heavy deployments if measuring database claim throughput.

### B05: Recovery and reconciliation

Instrument controlled hooks in test mode around DB transaction and Kubernetes apply. Terminate a test worker after the apply but before finalising the database, then restart. Repeat before apply and simulate network timeout with unknown outcome. Compare states, labels/generation/version, leases, active job count and time to repair. Inject drift to a managed field and verify policy response. Never claim a recovered deployment unless the actual app endpoint is healthy and matches expected version.

### B06: Preview lifecycle and HPA

For preview tests, create two trusted same-repo PRs with different versions. Measure build-to-live time and cleanup after closure, check namespace, secrets and exact URLs. Close during a delayed build and check no resurrection. For HPA, configure CPU requests and limits, min/max and target. Use a CPU-intensive demo endpoint under staged load to observe replica changes, P95, utilisation, errors and scale-down cooldown. Do not run hibernation simultaneously.

## 5. Result capture template

Each run should retain:

| Field | Example placeholder |
|---|---|
| Test ID | B02 / T16 |
| Commit / image digest | <actual values> |
| Date/time, machine | <actual time, CPU, RAM, storage> |
| Environment | local k3d or AWS region/instance |
| Versions | Docker, K3s/Kubernetes, PostgreSQL, app, k6 |
| Config | replicas, limits, rollout timeout, probe intervals, surge policy, worker count |
| Dataset/workload | requests/sec, duration, image size, cache status |
| Baseline | exact methodology |
| Samples | per-run raw output or metrics export |
| Result | median/P95, failures, availability, limitations |
| Reproduction | command/script and commit |

Keep benchmark results in docs/benchmarks or reports under dated directories with raw k6 output, DB query evidence, Prometheus exports and meaningful log excerpts. Avoid storing secrets. Use measured units (seconds/ms, MiB, requests/sec, count). If the target misses, report actual numbers and analyse cause. Do not invent or round to an unsupported improvement.

## 6. Resume and demonstration rule

Once a feature has passed verification, use simple specific language about the implemented system and only measured numbers. Examples of future bullet structure:

- Built a Docker/Kubernetes deployment platform with GitHub Actions and concurrent workers, achieving [measured] reduction in [defined metric].
- Provisioned [actual cloud resources] with Terraform and implemented verified rollbacks, restoring healthy workloads in [measured conditions].
- Added Prometheus/Grafana monitoring, [verified scaling/wake feature], reducing [defined app memory metric] by [measured result].

If AWS setup, HPA or hibernation remains planned or incomplete, leave it out of achieved bullets or identify it as in progress. Keep the actual logs and test instructions available for interview follow-ups.
