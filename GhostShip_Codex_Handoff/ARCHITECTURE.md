# GhostShip | Architecture and engineering design

**Proposed HLD and LLD, v0.1.** The project is planned. Interfaces, table fields and algorithms below are recommendations for a consistent implementation, not descriptions of code that already exists.

## 1. High-level design

Use a modular monolith for the management API and an independently running worker from the same Python codebase. PostgreSQL persists desired state, jobs, versions and history. Kubernetes provides workload orchestration. GitHub Actions builds images; the GhostShip worker deploys on Kubernetes. Traefik routes requests. Prometheus and Grafana provide operational visibility.

```mermaid
flowchart TD
    U[Developer] --> UI[Next.js dashboard]
    U --> GH[GitHub repository]
    UI --> API[FastAPI control plane]
    GH --> CI[GitHub Actions]
    CI --> REG[GHCR]
    CI -->|Verified build result| API
    GH -->|Signed webhooks| API
    API --> DB[(PostgreSQL)]
    DB --> W[Deployment workers]
    W --> K[Kubernetes API]
    K --> P[Application pods]
    REG -->|Pull image| P
    NET[Visitor] --> T[Traefik]
    T --> S[Kubernetes services]
    S --> P
    T --> M[Prometheus]
    P --> M
    W --> M
    M --> GA[Grafana]
    M --> API
```

### Separation of responsibilities

| Component | Responsibilities | Does not own |
|---|---|---|
| Dashboard | Configuration forms, operations, current status, logs and metrics | Deployment execution |
| FastAPI | Auth, validation, event intake, desired state and job creation, read API | Long blocking rollout waits |
| PostgreSQL | Durable records, consistency, event dedupe, job claims, configuration and history | High-volume time series |
| Worker | Deployment state machine, Kubernetes CRUD, capacity policy, health checks, retry and rollback | Application business logic |
| Reconciler | Observe desired vs actual, schedule corrective jobs, report drift | Independent conflicting mutations |
| GitHub Actions | Test, build, publish and report images | Direct production cluster access |
| Kubernetes | Scheduling, container lifecycle, service discovery, health and rolling updates | GhostShip release ordering/history/rollback decision |
| Traefik | Host-based HTTP(S) routing and metrics | Project ownership and desired deployment policy |
| Prometheus/Grafana | Time-series scraping, query and observability | Authoritative app configuration |

Whenever possible use a typed Kubernetes client with scoped credentials rather than constructing shell commands from user input. Terraform provisions host infrastructure independently of each normal app deployment.

## 2. Runtime topology

```mermaid
flowchart TD
    I[Internet or local browser] --> D[DNS]
    D --> T[Traefik ingress controller]
    T --> SP[Production service]
    T --> SQ[Preview service]
    T --> CP[GhostShip UI and API]
    SP --> P1[Production pod A]
    SP --> P2[Production pod B]
    SQ --> Q1[Preview pod]
    CP --> DB[(Platform PostgreSQL)]
```

- Platform namespace contains management UI/API, deployment worker(s), and state DB if hosted in the cluster.
- Application namespaces are separated by environment, e.g. `gs-p42-prod`, `gs-p42-pr-21`. A namespace per environment is simple for cleanup and quotas.
- Observability namespace contains Prometheus and Grafana; use bounded retention and persistent storage if needed.
- Workload manifests include Deployment with image digest, resource requests and limits; ClusterIP Service targeting correct port and app labels; Ingress for hostname; ConfigMaps and Secrets; optionally ResourceQuota, LimitRange, NetworkPolicy, HPA.
- Labels identify GhostShip ownership, project, environment and revision. Do not vary the stable Service selector by revision when doing rolling updates. Use annotations for generation and operation IDs.
- Use deterministic namespace/resource names and unique hostnames generated from validated slugs and stable IDs. All resource ownership and deletion checks must be based on ID/labels, not a user-supplied arbitrary namespace name.
- Use one workload container initially. Postgres/Redis in a hosted application are external dependencies or separately administered resources. A full multi-service app is future scope.
- Configure non-root and least-privilege defaults, drop unnecessary capabilities, avoid host mounts, host network, privileged mode, and application service account token mounting unless specifically required.
- Real isolation requires policies and a restricted security model. Namespace separation alone is insufficient for hosting hostile code.

## 3. GitHub build and deployment contract

### Integration approach

Use an allowlisted repository, known workflow path and configured production branch. The trusted reusable workflow (or template copied into the repo) runs tests, builds the Dockerfile in the correct context, pushes a tag associated with the commit SHA, obtains the registry-returned image digest, and sends a structured result to GhostShip. The public image can be pulled anonymously if the package is public. Private package support uses read-only registry credentials scoped to the package.

Earlier discussion described a workflow-completion webhook. A completion event alone does not provide a trustworthy exact image digest. Two viable integrations follow.

| Option | Mechanism | Trade-off |
|---|---|---|
| A (proposed) | Authenticated workflow callback reports digest; signed GitHub events set latest desired intent; verify repo/run/commit/ref, workflow identity and successful result via GitHub API or equivalent trusted metadata | Straightforward to build; manage per-project token or OIDC, ordering and API limits |
| B | Signed workflow_run webhook, then fetch build artifact/metadata for the known run via restricted GitHub API credentials | Strong GitHub-origin event path; more API/artifact handling |
| Future | GitHub App, installation tokens, OIDC attestation and signed image provenance | Stronger scalable identity; adds initial scope |

A callback from a successful publishing step can arrive before the overall GitHub run finishes. Use a terminal successful trusted run or explicitly define a final trusted gate before deployment becomes eligible. Bind digest to that run and commit. If events arrive out of order, retain pending metadata and reconcile when both intent and build are verified. Reject arbitrary image paths, out-of-scope refs, and unknown workflows. Do not grant GitHub runners cluster-admin credentials.

Example callback payload (provisional interface).

```json
{
  "repository_id": 123456789,
  "workflow_run_id": 248,
  "run_attempt": 1,
  "workflow_path": ".github/workflows/ghostship.yml",
  "event": "push",
  "ref": "refs/heads/main",
  "commit_sha": "example-full-commit-sha",
  "environment": "production",
  "image_ref": "ghcr.io/example/demo@sha256:example-digest",
  "status": "success"
}
```

For trusted same-repo PRs use PR number and head SHA. Verify current PR head and open status using authoritative GitHub metadata. The default pull_request workflow SHA may be a synthetic merge commit, so explicitly select and record which commit is built. Do not use a privileged pull_request_target flow to execute untrusted fork content. Reject forks by default until a genuinely safe build model exists.

### Event ingestion and ordering

- Read raw webhook body, validate HMAC-SHA256 and compare securely. Use X-GitHub-Delivery as unique delivery identifier, validate event type and repository ID.
- Record accepted event + desired environment update + new job where eligible in a short DB transaction, acknowledge promptly. On duplicate delivery return consistent success without a second job. Deduplicate the logical operation separately (e.g. env, build/run attempt, desired generation).
- A push or PR event sets desired source revision; use canonical current branch/PR head to filter delayed or redelivered events. Do not use lexicographic commit SHA or completion time to decide which build is newer. A force push is a new intent even if the commit existed before.
- Increasing environment generation fences stale operations. A build must match current eligible intent unless the owner deliberately requests rollback/redeploy. If newer build finishes first, late build from old commit is recorded as superseded.
- A closed PR updates desired state to deleted, invalidates outstanding generations, and queues cleanup. Do not recreate a closed environment on a delayed completion. A legitimate reopen creates a new generation or new environment identity.
- Keep an audit trail of ignored, declined, successful and failed events without retaining secrets.

## 4. Deployment workflow

```mermaid
sequenceDiagram
    participant CI as GitHub Actions
    participant API as API
    participant DB as PostgreSQL
    participant W as Worker
    participant K as Kubernetes
    CI->>CI: Test, build, push image
    CI->>API: Authenticated build result
    API->>DB: Validate intent, persist job
    W->>DB: Claim job and lease
    W->>W: Check generation, limits, image
    W->>K: Apply resource configuration
    K->>K: Pull image, start pods and probe
    W->>K: Observe rollout and ready endpoints
    alt Healthy current revision
        W->>DB: Commit verified active release
    else Failed or stalled rollout
        W->>K: Restore prior known-good revision
        W->>DB: Record verified rollback outcome
    end
```

Manual deployment skips CI and references an approved image digest. API mutating operations enqueue durable jobs and return 202 with job/deployment IDs. Use bounded timeouts for registry and Kubernetes queries, transient retries with jittered exponential backoff, explicit terminal failures and stored error categories.

### Deploy attempt states

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Validating
    Queued --> Cancelled
    Queued --> Superseded
    Validating --> Rejected
    Validating --> Deploying
    Deploying --> Verifying
    Deploying --> Failed
    Verifying --> Active
    Verifying --> Failed
    Failed --> RollingBack
    RollingBack --> RolledBack
    RollingBack --> RollbackFailed
    Active --> Superseded
```

A failed initial deployment has no prior revision. Keep its diagnostic status terminal. If an attempt is superseded mid-flight, it should finish safely or stop without overwriting a newer desired generation. Observe actual state, then allow the newest intent or delete to reconcile.

### Environment desired state and observed state

Separate lifecycle state (desired run/stop/delete and optional sleep policy), desired revision and observed status from deployment attempt states. Example environment UI statuses: Pending, Running, Updating, Stopped, Sleeping, Waking, Degraded, Deleting, Deleted. A sleeping environment still remembers its last active release. A manual stop is explicit and must not automatically wake.

## 5. Database design (suggested relational schema)

Use UUID or bigint identifiers and UTC timestamps, SQLAlchemy and Alembic. Add foreign keys, uniqueness, check constraints and indexes with real query patterns. Use append-only history for lifecycle events and audit records. Separate secret references from plaintext values. Do not claim all schema details are decided.

| Table | Key fields / constraints |
|---|---|
| users | id, email unique, role, auth identity, created_at |
| projects | id, owner_id FK, slug, repo_id, repo_full_name, branch, dockerfile_path, build_context, repo/workflow policy, default_port, settings; UNIQUE(owner_id, slug) |
| environments | id, project_id, kind prod/preview, external_key (e.g. main or PR number), namespace, desired_state, desired_sha, desired_revision_id, active_revision_id, desired_generation, observed_generation/status, capacity and scaling policy, timestamps; UNIQUE(project_id, kind, external_key); tombstone for closed/deleted environments |
| builds | id, project_id, repo_id, workflow_run_id, run_attempt, commit_sha, source_ref, pr_number, image_digest, status, build URL and timestamps; UNIQUE(repo_id, workflow_run_id, run_attempt) |
| revisions | id, environment_id, build_id optional, image_ref by digest, config snapshot/version and secret version references, created_at, known_good flag or verified_at |
| deployments | id, environment_id, revision_id, generation, status, cause, previous_revision_id, start/finish timestamps, error, rollback status, actor; logical unique operation key |
| jobs | id, env_id, deployment_id optional, type, generation, priority, state, attempt, max_attempts, available_at, lease_owner, lease_until, lease_epoch, last_error, idempotency_key unique |
| deployment_events | id (ordered), deployment_id, env_id, seq, event_type, sanitized detail, timestamp; UNIQUE(deployment_id, seq) where used |
| domains | id, env_id, hostname unique, routing status, TLS reference |
| environment_variables | id, env_id, key, kind, config version or secret reference; UNIQUE(env_id, key, version) |
| webhook_events | delivery_id unique, repo_id, event type, status, payload hash, timestamps, outcome |
| audit_logs | id, actor, action, target_type/id, redacted before/after, timestamp |
| optional capacity reservation | env_id, generation, requested CPU/RAM, surge allowance, released_at; admission serialized under a cluster row lock |

A separate revisions table refines the original builds/deployments proposal. It makes manual rollback reproducible by retaining both the image digest and runtime configuration version. Secret values should be maintained using secure versioned references. No old production secret should automatically be copied into a preview.

```mermaid
erDiagram
    USER ||--o{ PROJECT : owns
    PROJECT ||--o{ ENVIRONMENT : contains
    PROJECT ||--o{ BUILD : produces
    ENVIRONMENT ||--o{ REVISION : versions
    BUILD o|--o{ REVISION : supplies
    REVISION ||--o{ DEPLOYMENT : attempts
    ENVIRONMENT ||--o{ DEPLOYMENT : receives
    DEPLOYMENT ||--o{ DEPLOYMENT_EVENT : records
    ENVIRONMENT ||--o{ JOB : schedules
    ENVIRONMENT ||--o{ DOMAIN : exposes
    ENVIRONMENT ||--o{ VARIABLE : configures
```

Index jobs by ready status + available_at + priority and environments by project/status. Index deployments by env_id and creation time, and events by deployment_id plus sequence. Unique constraints protect the workflow even when multiple API replicas process the same request. Store only the metrics summaries needed for operation records in Postgres; time series belong in Prometheus.

## 6. Persistent jobs, concurrency and fencing

### Producer-consumer

The API produces jobs, a pool of Python workers consumes them. A PostgreSQL queue suits small workloads and atomic job + deployment creation. Example claim logic (illustrative SQL, refine schema first).

```sql
WITH candidate AS (
  SELECT id FROM jobs
  WHERE state = 'queued'
    AND available_at <= now()
  ORDER BY priority DESC, available_at, id
  FOR UPDATE SKIP LOCKED
  LIMIT 1
)
UPDATE jobs j
SET state = 'running',
    lease_owner = :worker_id,
    lease_until = now() + interval '30 seconds',
    lease_epoch = lease_epoch + 1,
    attempt = attempt + 1
FROM candidate
WHERE j.id = candidate.id
RETURNING j.*;
```

Commit the claim promptly. Do not keep a DB transaction open while waiting for Kubernetes. A worker heartbeat extends its lease only if owner, lease_epoch and state still match. A sweeper requeues expired leases under a bounded retry budget. Keep terminal exhausted jobs visible and manually retryable. Use backoff + jitter for transient errors; do not endlessly retry validation errors or a known-bad image. Use bounded concurrency, queue depth metrics, admission and max in-flight per environment. Add priority aging if lower priorities starve.

### Environment serialization and stale-worker protection

Job locking alone doesn't prevent two different jobs from mutating the same deployment. Coordinate all deploy/rollback/scale/sleep/wake/delete/reconcile operations through an environment-level lock, using a PostgreSQL advisory lock on a stable environment identifier or a separate lease row with a fencing epoch. Prefer separate environments executing concurrently, same environment serialized.

- Session advisory locks require a dedicated DB connection and reliable cleanup. Do not use transaction-pooling mode for session-scoped locks. Avoid long-running SQL transactions. Release the lock in finally; if lost, stop writes.
- Generations and operation tokens protect stale DB finalisation. Write completion via a conditional update that matches current desired generation and claimed lease epoch. Re-read state before each destructive or version-changing call.
- PostgreSQL and Kubernetes do not share a transaction. A lease expiry or lost DB connection can leave an in-flight Kubernetes write. Use deterministic names, labels/annotations, read-after-write observation, and Kubernetes resourceVersion/UID conditional updates or deletes wherever relevant. A worker must not blindly delete or override resources owned by a newer generation. If full fencing of all external writes is unavailable, document the residual race and test recovery via reconciliation. Do not claim exactly-once distributed side effects.
- Do not hold the global capacity lock for rollout duration. Reserve capacity transactionally, then release on failure/supersession/deletion. Reconcile orphan reservations.

### Reliability invariant

An accepted response implies that the intended operation is durably recorded. Only the latest authorised intent should become active (manual rollback creates a new intent). Each logical job may be attempted more than once; repeating a job converges on the same desired objects and records. All mutations are explicit and auditable. Observe before assuming success.

## 7. Health checks, rolling updates and rollback

Kubernetes Deployment uses RollingUpdate, with e.g. maxUnavailable=0 and maxSurge=1 for a small app when capacity permits. Readiness should exercise the app's ability to serve; liveness checks detect failures that warrant restart; startup probes give slow-starting apps time. Wait for the correct observed generation and updated/available replicas, and verify expected image and service endpoints. Optionally perform an HTTP smoke check through the hostname. Use the configured progress deadline and an independent worker timeout.

During rollout, an old healthy replica continues serving until a new replica becomes ready under the chosen policy. Kubernetes may temporarily serve both versions, so API and data compatibility matter. Configure shutdown grace and connection draining if needed. Old healthy Pods may be gradually terminated before a later failure; no guarantee of zero request drops on a single node. Test repeated requests during a rollout.

On failure, attempt restoration of the previously known-good immutable revision (including compatible settings). Update the Deployment and verify recovery. Record failure and rollback separately; rollback failure remains visible and does not become success. Guard against concurrent newer intents. Manual rollback uses same workflow and records a new deployment. Never assume rolling back the application undoes database migrations, external side effects or rotated secrets.

Simple alternative considered: blue-green uses two full release stacks and switches the Service after checks. Canary routes a fraction of traffic to new revision and compares SLO metrics before promoting. Both are useful future deployment strategies, but rolling updates are the initial default.

## 8. Reconciliation and infrastructure drift

A controller periodically enumerates managed environments and reads actual Kubernetes resources. Desired state in PostgreSQL includes active intended revision, running/stopped/deleted state, generation, ownership, target replicas and scaling policy. Actual state includes object existence/generation/image, endpoints, observed condition, replica count, ingress and Pod events. Only compare fields GhostShip owns; ignore status/defaulted fields and HPA-managed replicas when autoscaling is enabled.

```mermaid
flowchart TD
    DB[(Desired state)] --> R[Reconciler]
    K[Kubernetes actual state] --> R
    R --> M{Mismatch?}
    M -->|No| OK[Update observation]
    M -->|Yes| P[Classify and enqueue operation]
    P --> W[Serialized worker]
    W --> K
    W --> DB
```

Examples:

| Situation | Behaviour |
|---|---|
| Worker crashes after creating resource | Observe matching env/revision/generation; resume verification and update database |
| DB says running but pod missing | Kubernetes Deployment normally replaces pod; reconcile missing Deployment only if still desired |
| Job lease expires | Requeue and resume idempotently, check generation |
| Config manually changed | Detect managed field drift; report, and repair if operator enabled policy |
| Closed preview remains | Tombstone drives idempotent deletion of owned resources |
| Desired stopped, HPA running | Remove/disable HPA for this explicit stop then scale down |
| DB unavailable | Pause new mutations; existing workloads continue independently as possible |
| Kubernetes API unavailable | Mark observation stale, retry with backoff; avoid destructive guesses |
| Unknown foreign resource | Do not delete, report conflict |

The controller enqueues corrections through the same worker path. Avoid two independent writers changing the same Deployment. Use short polling with rate bounds initially. Watches and resourceVersion-based resync may improve responsiveness later. Distinguish planned changes from external drift.

## 9. Ghost Mode architecture (next phase, provisional)

The request path must still find a live component when the app has zero Pods. Introduce a small always-running wake gateway for opt-in environment hostnames. Traefik routes these to the gateway, which identifies the approved environment from hostname and forwards traffic to its Kubernetes Service when ready. Existing non-hibernating app routes may bypass the gateway. Avoid requiring an Ingress switch at exactly the sleep transition; a stable path simplifies wake.

```mermaid
flowchart TD
    V[Incoming request] --> T[Traefik]
    T --> G[Wake gateway]
    G --> S{Environment state}
    S -->|Ready| A[App service]
    S -->|Sleeping or waking| J[Find or enqueue one wake job]
    J --> W[Worker scales to one]
    W --> K[Wait for ready endpoints]
    K --> A
    J --> R[Wake page or 503 retry]
    S -->|Stopped or deleted| E[Stopped or unknown response]
```

Idle watcher uses fresh HTTP traffic metrics and gateway last_activity/active connections. Only sleep when eligible, no rollout or pending mutations, no requests in flight and a configurable idle threshold elapsed. Acquire environment serialization before issuing scale-to-zero. Recheck activity inside the mutation protocol and handle race where a new request arrives during transition by scheduling wake and preventing an obsolete sleep intent from winning. Keep a monotonic generation and distinct sleep/wake states.

Single-flight means many callers join the same logical operation. Under an environment lock or a transactional conditional state change plus unique wake-job key, transition Sleeping to Waking once, enqueue one wake job, and return the existing job state to other requests. A unique active wake constraint protects concurrent replicas. Worker scales to one or configured fixed baseline and verifies readiness. If a worker crashes, lease/reconciliation recovers. If wake fails, record error, bounded retry and recovery action. Retain the last active image/config; hibernation is a resource state, not a new release.

The minimal wake UX is a GET browser page with polling and automatic redirect or a 503/Retry-After API response. Do not silently retry unsafe methods. A mature reverse proxy needs streaming, limits, timeout, header handling and WebSocket semantics; initial scope can restrict supported sleeping HTTP workloads. Bound incoming waits and memory; do not accumulate 100 request bodies until an app wakes. Exclude background workers and long-lived streaming sessions. No wake of manually stopped or deleted apps.

HPA and hibernation both change replica count. Initially choose one policy per environment to prevent conflicting controllers. HPA uses Kubernetes metrics-server and configured CPU requests. Later a unified policy or event-driven scaler can support scale-from-zero plus load scaling.

## 10. Resource management and scheduling

Use Kubernetes CPU/memory requests for scheduling, limits for caps. CPU is time-shared (may throttle); exceeding a memory limit may cause OOM termination. Reserve capacity for the platform, DB, monitoring, system and rolling-update surge. Conservative admission accepts work only within an operator-defined budget and Kubernetes allocatable resources. Quotas guard each namespace; record pending Pods and resource-related errors. Do not infer safe headroom solely from instantaneous usage.

The original scheduling example had three hypothetical 8 GiB servers with 2, 5 and 1 GiB available. A 4 GiB request fits only server 2. If multi-cluster support is added, compare round-robin among eligible hosts, least allocated, best fit and priority. Kubernetes remains responsible for pod placement inside selected clusters. Measure fragmentation, rejected jobs, utilisation balance and queue delay. Custom scheduler is deferred.

## 11. Monitoring, logs and operational endpoints

```mermaid
flowchart TD
    W[Worker and API metrics] --> M[Prometheus]
    K[Kubernetes state and resource metrics] --> M
    T[Traefik request metrics] --> M
    M --> G[Grafana]
    M --> A[Control plane query API]
    M --> AL[Optional Alertmanager]
```

Expose platform /healthz or /livez for process and /readyz for dependency readiness where appropriate. Platform metrics include queue depth, job claims/retries, deployment duration histogram, rollout outcomes, active jobs, reconciliation mismatch count, wakes and durations. Runtime monitoring sources include kube-state-metrics and kubelet/cAdvisor or supported container metrics; metrics-server is a separate source for HPA and kubectl top. Traefik HTTP counters and duration histogram provide request rate, 5xx ratio and P95. Avoid placing commit SHA, unique request IDs, secret/URL query strings or arbitrary high-cardinality labels on every time series.

Use event or histogram aggregation to calculate P50/P95/P99 instead of averaging individual service percentiles. On dashboard show unknown or stale samples as such. Alert when repeated failed deployments, queue backlog, high 5xx or excessive restarts exceed configured thresholds, and provide a runbook.

SSE for one-way deployment progress/logs. API streams persisted event rows with ordered IDs and resume cursor (Last-Event-ID), interleaving heartbeats. For live pod log streams use Kubernetes log API with bounded tail, filtering, cancellation when client disconnects, and backpressure. Event stream history is durable in DB; pod logs may disappear. Optional Loki adds aggregation and longer retention. Link GitHub Actions logs instead of reimplementing the entire build log service first.

## 12. Proposed API contract and modules

All management endpoints require operator authentication and environment/project ownership unless explicitly authenticated via a separate webhook/build credential or public health endpoint. Use validation and structured errors with correlation IDs.

| Method / route | Purpose |
|---|---|
| GET /api/v1/projects | List owned projects |
| POST /api/v1/projects | Register trusted repo/image project |
| GET/PATCH /api/v1/projects/{id} | View/update project settings |
| DELETE /api/v1/projects/{id} | Request scoped deletion |
| GET /api/v1/projects/{id}/environments | List production and previews |
| GET /api/v1/environments/{id} | Desired/observed state and URL |
| POST /api/v1/environments/{id}/deploy | Create manual deployment from eligible digest |
| POST /api/v1/environments/{id}/rollback | New release intent from retained known-good revision |
| POST /api/v1/environments/{id}/restart | Rollout restart via queued operation |
| POST /api/v1/environments/{id}/stop | Explicit stop |
| POST /api/v1/environments/{id}/start | Explicit start |
| PATCH /api/v1/environments/{id}/resources | Configure limits and scaling mode |
| DELETE /api/v1/environments/{id} | Scoped cleanup and tombstone |
| GET /api/v1/environments/{id}/deployments | Release history |
| GET /api/v1/deployments/{id} | Attempt/job details |
| GET /api/v1/deployments/{id}/events | Persisted deployment events / SSE |
| GET /api/v1/environments/{id}/logs | Bounded streamed Pod logs (SSE or text) |
| GET /api/v1/environments/{id}/metrics | Bounded query for charts |
| POST /integrations/github/webhook | HMAC-verified GitHub event intake |
| POST /integrations/github/build-result | Authenticated trusted build result |
| POST /internal/environments/{id}/wake | Scoped internal wake request, not a public arbitrary mutator |
| GET /healthz, /readyz, /metrics | Operational endpoints; restrict sensitive metrics as needed |

Recommended module boundaries: auth, projects, integrations/github, deployments, orchestrator, routing, jobs, resources, monitoring, logs, hibernation, reconciliation, common configuration and DB. Use interfaces/adapters for GitHub and Kubernetes, repositories for DB operations and service-level transactions. Avoid microservices by default. Illustrative repository layout is in IMPLEMENTATION_PLAN.md.

## 13. Infrastructure topology and cloud deployment

```mermaid
flowchart TD
    IN[Internet] --> DNS[Wildcard DNS]
    DNS --> SG[AWS security group]
    subgraph AWS[AWS VPC and public subnet]
        SG --> EC2[Ubuntu EC2 host]
        EC2 --> T[Traefik / K3s]
        T --> CP[GhostShip control plane]
        T --> AP[Hosted apps]
        CP --> DB[(PostgreSQL on persistent storage)]
        AP --> M[Prometheus / Grafana]
        CP --> M
        EC2 --> EBS[EBS volume]
    end
```

Terraform variables specify region, instance type, SSH/SSM access policy, disk size, optional static IP and domain. Terraform plan should show expected resources before apply. Use private state with no credentials in Git; cloud-init/bootstrap scripts handle OS setup, install a version-pinned K3s and ensure restart behaviour. Keep K8s API and database off public ingress; restrict SSH to owner address or use appropriately configured SSM. Allow inbound 80/443 only as needed; expose dashboard behind authentication. Cert-manager with DNS-01 can manage wildcard TLS if the selected DNS provider and credentials are configured. Use a scoped DNS token. Local development uses k3d, local DNS/hosts, dev registry access or image import; avoid mandatory cloud resources.

The budget discussion targeted roughly 4 vCPU and 8 GiB RAM for a comfortable demo, but measure actual minimum and choose a cost-compatible instance. Single-node K3s control plane, applications and platform share failure domain. Persist Postgres and essential config, define backup/restore and storage deletion behavior. Terraform destroy removes managed demo infra when approved, verify public IPs, disks, snapshots and other retained resources separately. Do not provision without checking appropriate account, cost and authorization.

## 14. Security and trust model

- Owner-only management for the first release. Validate identity/session and protect state-changing requests against cross-site abuse. Never infer authorised scope from hostname or project slug alone.
- Only trusted GitHub repositories and vetted images; exact image refs, known repo/workflow identity and signature/callback checks. No executing random Dockerfiles with platform credentials.
- GitHub Actions least-required permissions. No privileged event handling of untrusted fork code. Pin dependencies/actions sensibly and keep secret tokens scoped and rotatable.
- Separate platform DB, worker credentials and workloads; use scoped Kubernetes service accounts/RBAC, owned namespaces and restrictions. Workloads must not access the Docker socket, host, service account tokens or cloud metadata unless explicitly authorised. Network policies and a supporting CNI configuration are essential where claimed. Test restrictions.
- Secrets via Kubernetes Secret references and protected at rest; Kubernetes Secret base64 alone is not encryption. Avoid sending secrets in logs, API responses, Git, image layers, metrics or Terraform state as plaintext.
- Rate-limit webhook/API operations as needed, cap job count/size, validate image and hostname, no user-controlled arbitrary shell or kubectl flags.
- Audit every administrative action with redaction. Keep a clear restore path and budget limits.
- Test no production credentials leak into previews. Public arbitrary-code hosting, strong multi-tenant isolation and VM-level sandboxing are excluded from MVP.

## 15. Important design trade-offs and further reading

| Choice | Rationale / limitation |
|---|---|
| K3s from start | Avoid separate Docker runtime engine then rewrite. Docker builds images; K3s uses containerd by default. Requires learning cluster fundamentals early |
| Postgres queue vs Redis | One durable transactional state store; queue polling can contend at higher scale. Redis/broker later if evidence warrants |
| Single node vs multi-node | Affordable demo and fewer dependencies; node loss and control plane are shared failure domain |
| Rolling vs blue-green/canary | Kubernetes built-in readiness-based rollout, lower initial complexity; rollback is still custom and mixed versions may coexist |
| SSE vs WebSocket | One-way log/event streams and reconnect semantics; WebSockets for genuinely bidirectional needs |
| Own deployment engine vs ArgoCD | Core SDE contribution and explicit lifecycle. A second controller on the same fields can conflict; future GitOps integration must establish ownership |
| Hibernation vs always-on | Frees idle workload resources at cost of cold start. No immediate EC2 bill reduction if node remains running |
| Reconcile vs assume atomic side effect | PostgreSQL and Kubernetes cannot commit together; periodic and job-based recovery accepts bounded eventual consistency |

Official references used for earlier planning and for checking implementation details against the selected versions:

- [K3s requirements](https://docs.k3s.io/installation/requirements), [networking and Traefik](https://docs.k3s.io/networking/networking-services), [runtime configuration](https://docs.k3s.io/advanced)
- [Kubernetes Deployments](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/), [health probes](https://kubernetes.io/docs/concepts/configuration/liveness-readiness-startup-probes/), [multi-tenancy](https://kubernetes.io/docs/concepts/security/multi-tenancy/), [HPA](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/)
- [GitHub webhook validation](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries), [delivery best practices](https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks), [workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows), [OIDC](https://docs.github.com/en/actions/reference/security/oidc), [secure use](https://docs.github.com/en/actions/reference/security/secure-use), [container registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [Docker image digest](https://docs.docker.com/reference/cli/docker/image/pull/), [resource constraints](https://docs.docker.com/engine/containers/resource_constraints/), [Docker Engine security](https://docs.docker.com/engine/security/)
- [PostgreSQL SELECT and locking](https://www.postgresql.org/docs/current/sql-select.html), [explicit locking](https://www.postgresql.org/docs/current/explicit-locking.html)
- [AWS Free Tier](https://aws.amazon.com/free/). Recheck current pricing, credit and region terms before running Terraform.
