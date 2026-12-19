# GhostShip | SDE and DevOps engineering handbook

This document captures every major engineering concept from the planning conversation, including the additional SDE features discussed after the initial architecture. All usages below are planned. A concept counts as demonstrated only after implementation, verification and explanation of limitations. Feature IDs refer to PROJECT_SPEC.md and the detailed design is in ARCHITECTURE.md.

## 1. SDE concepts already in the initial design

| Concept | Meaning | GhostShip application |
|---|---|---|
| Concurrency | Multiple operations overlap in time | Many deployment requests and workers; per-environment serialization |
| Parallelism | Work actually executes simultaneously | Workers deploy separate apps on available compute |
| Asynchronous processing | Request returns before long work completes | API durably queues deployment, worker performs rollout |
| Database transactions | Atomic consistent DB changes | Record desired version, deployment attempt and job together |
| Idempotency | Repeating an operation has same intended effect | Duplicate webhooks, repeated reconcile and deploy attempts |
| State machines | Defined states and valid transitions | Release/job/environment lifecycle |
| Fault tolerance | Continue or recover from partial failure | Job leases, retries, Kubernetes restarts, verified rollbacks |
| Reverse proxy | Server routes client requests to upstream services | Traefik hostname routing |
| Load balancing | Distribute requests between ready instances | Kubernetes Services/Traefik |
| Resource allocation | Assign bounded computing resources | CPU/RAM requests, limits, quotas and admission |
| Networking | DNS, TCP/IP, ports, HTTP(S), service discovery | Browser to ingress to service to pods |
| Event-driven architecture | Trigger processing from events | Git push/PR, build result, desired state change |
| Real-time communication | Notify UI as state changes | SSE for events and logs |
| Authentication and RBAC | Verify identity and restrict actions | Operator API, Kubernetes roles, integration credentials |
| Database locking | Coordinate concurrent DB access | Job claims and per-environment operation locks |
| Horizontal scaling | Add replicas or workers | Worker pool, apps and potentially API replicas |
| Data consistency | Maintained logical relationships | DB intent, release records, Kubernetes observed state |
| Eventual consistency | External systems converge over time | Kubernetes reconciliation after partial failure |
| Backpressure | Limit incoming work to available capacity | Queue bounds, rate limits, bounded streaming, admission |

## 2. Backend and database engineering in depth

### API design and asynchronous execution

Long-running deployment requests should not occupy an HTTP request for minutes. API validates inputs, writes job and desired state atomically, returns 202 Accepted and a job ID. UI reads progress or consumes an event stream. Use typed schemas, useful status codes (invalid 400/422, unauthorised 401/403, conflict 409, accepted 202), predictable paging and stable IDs. Distinguish accepted from completed. Jobs survive API restarts. Synchronous kubectl in a request handler is simpler but blocks HTTP and loses durable progress if the server crashes.

**Question:** What if FastAPI crashes after returning 202?  
**Answer:** The transaction already committed the job and requested deployment. Independently running workers can continue. If acknowledgement was lost, retry with the same logical idempotency key and return existing state. Test by restarting API after submission.

### Producer-consumer pattern and persistent job queue (F14)

The API produces work. Workers claim queued records. A durable producer-consumer system isolates request latency from deployment latency and permits concurrency. Use SELECT FOR UPDATE SKIP LOCKED plus atomic claim. Example: worker 1 locks job 1, worker 2 skips it and claims job 2. Different applications can deploy concurrently. Add availability time, priority, lease owner/epoch, retry count, heartbeat, last error and terminal failure status.

Use a job priority for urgent user stop/delete/recovery if needed and avoid starvation. When many jobs are queued, bound in-flight operations and return an appropriate busy response rather than exhaust the node. No Redis required initially. Redis Streams/Celery, RabbitMQ or a managed message broker could be appropriate at larger scale; they add integration and delivery semantics complexity.

**Question:** Why PostgreSQL for the queue?  
**Answer:** Jobs and deployment records must be created together. Postgres gives durable transactions and row locks. At this scale a dedicated broker is additional operational overhead. Measure claim throughput, DB locks, queue wait and recovery to determine when it becomes a bottleneck.

**Question:** Can a job run twice?  
**Answer:** Yes. A lease expires after a crashed worker or an operation times out. Design for at-least-once attempts with idempotent effects and conditional ownership/generation checks. No blanket exactly-once claim.

### Transactions, ACID and indexing

Atomicity means all related DB statements commit or none do; consistency means constraints hold; isolation governs concurrency visibility; durability means committed state survives a DB restart under its persistence guarantees. Within one transaction write desired intent, deployment attempt and job. Use unique constraints as a concurrency-safe guard, not only an application check. Keep transactions short. READ COMMITTED with targeted locks/conditional updates may suffice; SERIALIZABLE is an alternative with transaction retries when needed.

Database indexing speeds relevant reads. Index ready jobs by state, availability and priority, environment history by environment/time, webhook delivery IDs by uniqueness, event sequence for stream resume. Excess indexing increases writes/storage; use query plans and representative workloads before optimisation. PostgreSQL relational schema is appropriate for projects, builds, environments, revisions, attempts and jobs. MongoDB could store documents flexibly but the project benefits directly from relational constraints and transactional queue claims.

**Question:** If a transaction commits but Kubernetes fails, can SQL rollback undo Kubernetes?  
**Answer:** No. The DB and Kubernetes are separate systems. A failure is recorded, retry or compensating rollback is scheduled and reconciliation converges desired and observed state.

### Row-level locking, advisory locks and race conditions

A row lock protects an existing row during a transaction, useful when claiming a queued job. SKIP LOCKED allows other workers to skip busy rows rather than wait. An advisory lock is an application-chosen coordination key in PostgreSQL; use a stable environment identifier to serialize all changes for that app. Session locks require the same connection until release. A lease row gives explicit timeout and epoch, but expiry alone does not stop an old worker. Use generations, conditional DB finalization and Kubernetes resource preconditions.

Concrete races:

| Race | Expected defence |
|---|---|
| Same webhook arrives twice | UNIQUE(delivery_id), logical deployment uniqueness |
| Two workers claim same job | Transactional lock and claim |
| Two jobs mutate same environment | Environment-level serialization |
| Older CI build completes last | Current desired commit + generation check |
| PR closes as deployment starts | Tombstone, generation invalidation and scoped cleanup |
| Old worker regains network after lease expiry | Ownership check and fencing, resourceVersion/UID constraints, reconcile residual race |
| Many simultaneous wake requests | Single-flight state change + unique active job |

**Question:** Why not a Python mutex or in-memory map?  
**Answer:** Separate worker processes or replicas have separate memory. A DB-backed lock/conditional state coordinates across workers and persists operation records across restarts.

### Idempotency, deduplication and retries

Delivery deduplication prevents repeating a webhook event. Logical operation deduplication prevents multiple events for the same build/env from creating extra intent. Idempotent infrastructure operations use deterministic resource names, desired configuration and observation. A deployment attempt may retry after the Kubernetes create succeeded but response was lost. Query existing object, validate ownership/generation, then apply if necessary. A duplicate active job must not create another rollout or overwrite a newer one.

Retry transient errors with capped exponential backoff and random jitter. Permanent errors such as invalid image, forbidden access or repeated failed health probes need clear terminal status/repair. A dead-letter queue can initially be a failed job state in Postgres with visible attempts and a manual requeue control. Worker lease and heartbeat distinguish long live work from abandoned work. Clock and network failures require conservative lease handling.

**Question:** What if a Kubernetes timeout means the operation actually succeeded?  
**Answer:** Treat the result as unknown. Inspect the owned object and release generation before retrying. The operation converges to the same state.

### State machines and deployment history

Explicit allowed transitions prevent impossible states, such as a failed first deploy becoming active without another verified rollout. Separate desired environment state, observed status, job status and deployment attempt outcome. Track immutable release configuration (image digest, settings and secret references) to make history and rollback reproducible. Use deployment events for progress and audit actions rather than mutating away evidence.

Examples: queued → validating → deploying → verifying → active; failed → rolling back → rolled back or rollback failed. Environment can separately be running, updating, sleeping, waking or stopped. Tests reject invalid transition, stale lease completion and duplicate logical jobs.

## 3. Distributed systems and reliability

### Event-driven architecture

GitHub pushes/PRs and CI completion events arrive asynchronously and may arrive out of order or be redelivered. Validate origin, deduplicate, persist promptly, process independently. Use authoritative branch/PR head where necessary. Events signal a change, the stored desired state governs actions. Polling alone is simpler but less responsive; periodic reconciliation complements webhooks when events are delayed or missed.

### Controller pattern, desired state and eventual consistency (F15)

Database says environment generation 12 should run image A. Kubernetes may still be at generation 11 or may already be healthy while DB says deploying. A reconciler periodically observes actual conditions and schedules corrective operations. This is a controller pattern. DB is authoritative for application intent. Kubernetes is authoritative for what actually runs. Neither is atomic with the other.

If worker crashes immediately after resource creation, the next worker/reconciler observes matching resources and completes verification instead of blindly creating duplicates. If manual edits change memory from 512 MiB to 1 GiB, compare only managed fields; report drift and optionally reconcile. Detect orphaned preview resources and complete cleanup only for owned resources. When desired stopped or deleted, do not recreate blindly. Keep HPA-owned fields outside GhostShip's control to avoid controller conflicts.

**Question:** Can GhostShip guarantee strong consistency across PostgreSQL and Kubernetes?  
**Answer:** There is no shared transaction. The DB's own invariants are transactional; the external resources converge with idempotent operations, generation checks, retry and reconciliation. A temporarily stale observed state is possible.

### Availability, fault tolerance and rollback (F06)

Kubernetes recreates failed Pods under Deployments; readiness gates traffic. GhostShip detects stalled releases, compares previous compatible revision, requests rollback and verifies recovery. A rolling update with readiness + maxUnavailable=0 + capacity can reduce downtime. Test continuously under load because startup, routing changes, connection draining and shared state can still cause failures.

- Rolling update: gradual replacement of old replicas, may mix versions.
- Blue-green: maintain two full versions and switch routing, needs duplicate capacity.
- Canary: send small controlled traffic fraction to new version and promote after metrics checks, requires traffic/analysis infrastructure.
- Immutable image digest identifies the precise artifact. Tags such as latest can move.
- Rollback can restore image/config but cannot reverse incompatible DB migrations or external side effects automatically.

**Question:** What happens when the only EC2 server fails?  
**Answer:** Everything on that server may become unavailable. A single-node K3s demo shows process/pod recovery and deployment safety but is not geographically redundant. Restore infrastructure/backup, or add multi-node/region design later.

### Horizontal scaling, load balancing and resource allocation (F13/F16)

Horizontal scaling adds worker or application replicas. Vertical scaling gives a node more resources. Stateless API workers can run behind a proxy and share PostgreSQL state. Deployment worker replicas consume the same queue and serialize per environment. HPA can adjust app pod replica count based on CPU target. It needs a metrics server and CPU requests. A Service provides a stable endpoint and sends traffic to ready pods. Replica scaling cannot fix a database bottleneck by itself.

Compare load-balancing algorithms conceptually: round robin rotates eligible endpoints; least connections prioritises fewer active connections; weighted balancing allocates different shares. GhostShip uses Kubernetes/Traefik routing rather than implementing a new generic proxy/load balancer. Check actual controller configuration before claiming a specific algorithm or connection guarantee.

Capacity admission examines requested CPU/memory, namespace quota, platform headroom, expected replica count and rolling surge. Resource limits prevent one app from consuming unlimited CPU/RAM; memory limit can cause OOM and CPU limit can throttle. Kubernetes scheduler assigns Pods to nodes. Custom cluster-placement algorithms are future work.

**Question:** Can you launch a new 4 GiB app on three servers with 2, 5 and 1 GiB available?  
**Answer:** Only the second meets the memory constraint. Best fit selects the most tightly fitting eligible host, least allocated chooses more headroom, round robin cycles through eligible nodes, priority affects scheduling order. For our single cluster Kubernetes does placement; GhostShip's own capacity policy controls admission. Later compare scheduling algorithms on request traces.

### Single-flight, scale-to-zero and wake-up (F12)

A sleeping app has no Pod; a live gateway must receive the next request. Multiple simultaneous requests check the same environment state under DB coordination. The first creates a wake job, other callers observe Waking and use the same operation. Worker scales to one and checks readiness. Idle detection uses fresh metrics and active connections. The system will not hibernate continuous workers or manually stopped apps. Bounded wait or 503 Retry-After avoids memory/resource blowup.

**Question:** 100 requests hit sleeping app at once. How many start operations should occur?  
**Answer:** One logical wake operation for that sleep epoch; workers may retry if interrupted. Requests arriving while waking receive progress or retry and should not cause 100 starts. Measure actual distinct wake jobs and Kubernetes transitions.

**Question:** Does scale-to-zero save money?  
**Answer:** It can free application memory and CPU capacity. A fixed EC2 VM still runs and incurs any applicable cost. Direct cost reduction would require fewer/smaller hosts or a billing model tied to workload usage.

## 4. Networking and operating systems

| Concept | Meaning and actual use in GhostShip |
|---|---|
| DNS | Maps app hostname to server public IP/target. Wildcard records cover project and PR subdomains, subject to certificate/domain setup |
| IP address / VPC | EC2 gets network addresses in a virtual network; Pods have cluster-network addresses |
| TCP / ports | Reliable connection to HTTP(S) listener on 80/443, backend application port like 8000, DB internal port |
| HTTP/HTTPS | Requests/responses, status, headers, TLS; certificate protects encryption/authentication of endpoint |
| Reverse proxy | Traefik receives request, selects route based on hostname and forwards to service |
| Service discovery | Kubernetes DNS and Service endpoints track ready pod destinations |
| Security group | AWS network access policy around VM; distinguish from app auth and Kubernetes NetworkPolicy |
| Connection draining | Give existing requests time to finish before old Pod terminates; test long requests separately |
| WebSockets | Bidirectional persistent connection; existing projects use them. GhostShip progress normally needs only SSE; hibernation excludes streaming/WebSocket apps initially |
| SSE | Server-to-browser stream, reconnect and event IDs; useful for logs/deployment progress |
| Process management | Linux systemd and K3s manage services; API and workers are independent processes; graceful SIGTERM |
| Containers | Isolated processes packaged with filesystem and dependencies; share host kernel; OCI images and container runtime |
| VM/EC2 | VM with virtual CPU/memory/network/storage and Linux guest; containers run inside it |
| Namespaces and cgroups | Linux mechanisms for resource visibility and CPU/memory accounting/limits; K8s namespaces are logical API scopes, distinct from Linux namespaces |
| Filesystem and storage | EBS, persistent volumes for database, ephemeral pod storage for stateless workloads |
| Resource scheduling | Requests reserve scheduling capacity, limits enforce usage boundaries; OOMs and throttling visible in events/metrics |
| Access permissions | Linux users/file permissions, IAM for AWS and RBAC for Kubernetes serve separate layers |

**Question:** How does a browser reach polypulse.apps.example.com?  
**Answer:** DNS resolves the external host. TCP/TLS connects to Traefik. Ingress matches hostname, selects Service, which connects to a ready Pod on its container port. The response travels back through the proxy. In-cluster traffic uses a service name/ClusterIP. Only required ports are exposed.

**Question:** Why containers instead of VMs for each app?  
**Answer:** Containers share the host kernel and are lightweight to run many apps. A VM has a separate guest OS boundary. Hosting arbitrary hostile code in ordinary containers needs stronger isolation; the initial trusted workload assumption is deliberate.

## 5. Design patterns actually planned

| Pattern | Use and value | Simpler alternative / trade-off |
|---|---|---|
| Producer-consumer | API emits durable jobs; worker consumes | synchronous endpoint is simpler but blocks and loses durable scheduling |
| State machine | Valid release/lifecycle transitions | booleans alone create ambiguous states |
| Controller / reconciliation | Compare desired and observed state, repair | one-shot scripts leave drift and partial failure |
| Repository | Encapsulate SQLAlchemy query/persistence functions with explicit service transactions | avoid excessive generic abstraction for trivial CRUD |
| Adapter | GitHub and Kubernetes integrations behind narrow interfaces, easy fakes | directly call SDK first if interface remains small |
| Strategy | Rolling now; future canary/blue-green or resource policy implementation | do not add empty framework for unimplemented strategies |
| Retry with exponential backoff | Transient infrastructure errors | immediate retries amplify failures |
| Single-flight | One wake operation for concurrent callers | in-memory lock is process-local and fragile |
| Idempotency | Unique event/job keys plus deterministic apply | request-only dedupe cannot survive crashes or multi-worker retries |
| Health-check | Determine readiness and recovery | process exists does not imply usable HTTP service |

Also use modular monolith boundaries. Keeping API/worker in one repository allows shared models and logic with independent execution. A move to separate microservices introduces network calls, distributed state and operational cost, and is deferred until demonstrated need.

## 6. DevOps concepts and concrete usage

| Concept / tool | Simple definition | Role in GhostShip and evidence |
|---|---|---|
| Git | Version control | Branch, commit SHA, PR, deployment history; show push → build |
| CI | Automated validation/build of a code change | GitHub Actions tests and builds images |
| CD | Automated delivery/deployment of approved build | GhostShip orchestration, readiness and rollback |
| Dockerfile | Instructions to build image layers | Demo workload and platform images; reproducible build |
| OCI image | Packaged immutable artifact referenced by digest | Build once, pull same version, rollback |
| Container registry / GHCR | Store and distribute images | Push from CI, pull into K3s; use read permissions |
| Kubernetes | Declarative container orchestration | Deployments, Pods, Services, namespaces, Ingress; show kubectl state |
| K3s | Lightweight Kubernetes distribution | Single-node cloud and local k3d workflow |
| Helm | Versioned templating/package management | Install platform and monitoring with values; dynamic apps via API |
| Deployment | Controller manages desired replicas and updates | Rolling releases, restart, rollback |
| Pod | One or more colocated containers | One stateless app container in initial supported workload |
| Service | Stable endpoint to selected ready Pods | Route to replicas; app endpoints change during rollouts |
| Ingress / Traefik | External HTTP routing to Services | Dynamic hostname URLs without exposed pod ports |
| Namespace | Logical resource scope | Platform separation and preview cleanup; not hard tenant isolation |
| Probes | Startup, readiness and liveness checks | Gate traffic, allow slow start, restart unhealthy process |
| ConfigMap / Secret | Configuration and sensitive references | Inject versioned config; secrets protected |
| RBAC | Roles, bindings and service accounts | Scope orchestrator; workload cannot mutate platform |
| HPA | Horizontal Pod Autoscaler | CPU-based scaling, min/max and target |
| Requests/limits/quota | Resource scheduling and enforcement | Cap deployments and isolate resource budgets |
| Terraform | Declare infrastructure and track state | EC2/VPC/subnet/security groups/EBS/IAM; plan and reproduce |
| IaC | Infrastructure defined as version-controlled configuration | Recreate demo environment from reviewed changes |
| Linux and cloud-init | Host OS, service/bootstrap automation | K3s install, logs, network, resource troubleshooting |
| Bash / Python | Script and automate operations | Bootstrap scripts, deployment worker, checking availability |
| AWS EC2 | Cloud VM | Host one K3s node |
| AWS VPC / IAM / EBS | Network, identity permissions, block storage | Provision network, scope management identity, persist data |
| AWS security groups | VM network access | Limit inbound access and protect API/DB |
| DNS / Cloudflare | Resolve subdomains | Wildcard DNS for production and previews |
| cert-manager / Let's Encrypt | Certificate issuance/renewal | TLS for approved domain, DNS-01 for wildcard where configured |
| Prometheus | Scrape/query time-series metrics | Resource usage, app request rates, queue health and timing |
| Grafana | Dashboards/visualisation | Operational panel showing rollout, memory, errors |
| Alertmanager | Deliver alerts | Optional alert rules/routing and operational handoff |
| Loki | Long-term log aggregation | Optional central log retention |
| Runbook | Steps to investigate and recover | Failed rollout, resource exhaustion, unreachable host, lost webhook |
| GitOps | Declarative versioned desired config with controller sync | Conceptual connection to desired state; optional ArgoCD later, avoid competing controllers |

## 7. Technical interview discussion guide

All answers below are design intent, to be changed into past tense only after demonstrated implementation.

1. **What does GhostShip do?** A developer registers a trusted repo or image. It builds through CI, deploys containerised HTTP workloads into Kubernetes, maintains release history and routing, monitors health, recovers failed releases, and optionally provisions preview environments and hibernates idle apps.
2. **Where is your own SDE logic?** Our API owns desired state, queue and durable events. Workers coordinate concurrency, verify artifacts, apply infrastructure, preserve ordering, decide rollback and recover partial operations. Kubernetes runs workloads and handles scheduling; GitHub builds images.
3. **Why FastAPI, PostgreSQL, K3s?** Familiar Python and Kubernetes integration, relational consistency and durable jobs, same small Kubernetes deployment model locally/cloud. Avoid additional services until needed.
4. **Why not directly deploy from Actions?** That is viable for one service but central deployment history, capacity, PR lifecycle, concurrent operations, rollback and reconciliation are GhostShip's features.
5. **How does rollback work if new app fails?** Observe deployment conditions and readiness; restore a retained immutable known-good release, verify endpoints, log outcome. If no previous version, report failed initial deployment. Data migrations require compatibility.
6. **How avoid stale builds?** Verify current desired commit/PR head and generation, not workflow completion order. An older operation may be recorded but must not become the active release.
7. **How do workers recover after crash?** Durable jobs + leases + heartbeats, deterministic Kubernetes object identity and reconcile actual state. Use conditional completion to avoid stale worker state.
8. **How scale this?** More stateless APIs/workers and app replicas, separate database and node capacity if necessary, later multi-node clusters. Per-environment serialization still limits same-environment mutations. Measure first.
9. **What is a single point of failure?** One EC2, one DB, and one cluster control plane limit node-level availability. Kubernetes restarts Pods on available nodes; HA, replication, backups and restore improve resilience at additional complexity.
10. **What monitoring signals matter?** Error rate, request throughput, latency percentile, CPU/RAM, readiness, restarts, queue depth and rollout/wake duration. Detect, diagnose, recover and verify.
11. **How does Ghost Mode work?** Opt-in idle policy scales to zero; always-running gateway receives traffic and creates one durable wake job; return ready traffic or retry while waking. Measure idle memory and cold-start cost; no fixed VM cost claim.
12. **What are the security boundaries?** Trusted workloads, authentication, verified build metadata and signed events, scoped RBAC, network/security policies, isolated previews and protected secrets. No arbitrary hostile-code SaaS.
13. **Can you use ArgoCD?** Yes, later if it owns a separate set of resources or GhostShip generates Git desired manifests. Avoid both controllers fighting over replicas/images. The MVP demonstrates continuous deployment and reconciliation itself.
14. **How do you defend 70%, 30s, 60%?** They were proposed targets only. Compare same manual workflow to automation, time from rollback decision to restored service, compare idle app memory before/after excluding unrelated services, and publish raw runs. See TESTING_BENCHMARKS.md.
15. **How would you handle multi-container apps?** Introduce service graph/manifest, dependencies, individual health policies, secrets and shared networking/volumes, and coordinate compatible updates. Start with one HTTP container to get core flow correct.

## 8. Evidence checklist for interview use

For each concept, locate the actual source module and test before claiming it. Keep architecture diagrams consistent with deployed system. Link benchmark script, environment, exact revision and result. Explain why existing tools are used and what code is ours. Use simple terms, distinguish target and achieved behaviour, and be explicit about single-node, trusted workloads and local budget constraints.
