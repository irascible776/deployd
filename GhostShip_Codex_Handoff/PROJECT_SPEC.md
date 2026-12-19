# GhostShip | Product and technical specification

**Design draft v0.1 · 19 December 2026**  
**Status:** Planned. Suggested implementation decisions require validation with Utkarsh.

## 1. Project objective and motivation

Build a lightweight, self-hosted application deployment platform. Think of the core functionality of Render or Vercel applied to Dockerfile-based web applications on a cloud server you control. A developer registers a repository, configures resources and a health endpoint, deploys a version and gets a URL. Subsequent changes can be deployed automatically. The platform manages running instances, rollback, logs, monitoring, temporary preview environments and eventually idle resource suspension.

Utkarsh selected this project to replace NexusRAG in a DevOps-oriented CV while preserving strong SDE interview value. He already has application and distributed systems experience in XIndia, PolyPulse and Ecotone. GhostShip adds Linux, networking, cloud infrastructure, CI/CD, container orchestration, deployment safety and operational monitoring. The project should remain a solo-developer-scale product.

The earlier comparison considered incident simulation, multiplayer infrastructure challenges, a browser IDE, flash sales, observability and other systems. GhostShip was selected because the infrastructure itself is the workload to manage and the engineering is directly useful to both backend SDE and DevOps/SRE roles.

## 2. Goals and boundaries

- Demonstrate a complete real deployment pipeline and an operational control plane.
- Build the deployment engine, persistent queue, lifecycle rules, reconciliation and wake-up coordination ourselves. Use Kubernetes, Docker, GitHub Actions, Terraform and established tools for their existing responsibilities.
- Prefer an incrementally demonstrable build, using one cluster on a laptop and later one EC2 VM.
- Keep the workload trust boundary small. Initially the operator installs or registers trusted repositories.
- Measure performance, concurrency, availability and failures using repeatable tests.
- Minimise operational cost. Cloud deployment should be short-lived during testing unless the owner chooses continued hosting.
- Keep UI functional and easy to demo. Avoid creating a full hosting company, billing system or framework detection engine.
- No claimed implementation or benchmark exists before code and evidence are produced.

## 3. Proposed product scope

| Scope | Decision / recommended default |
|---|---|
| Workloads | Dockerfile-based stateless HTTP applications and existing allowlisted OCI images |
| Users | Single owner / trusted operator initially |
| Cloud | AWS EC2 for the demonstration, any compatible Linux host possible |
| Runtime | Kubernetes via K3s from day one, local k3d for development |
| Regions | One region and one cluster initially |
| Deployment strategy | Health-checked rolling updates and manual/automatic rollback |
| Workload topology | Start with one app container per environment, optional external dependencies configured through environment variables |
| Git integration | Reusable or templated GitHub Actions workflow and repository webhooks |
| Differentiators | PR preview isolation and cleanup, Ghost Mode (scale-to-zero and wake-up) |
| SDE focus | Concurrent deployment workers, robust ordering, idempotency, state machines, recovery and reconciliation |

The user explicitly selected GhostShip. The specific workload and Git integration choices above are recommendations, with the unresolved choices listed in Section 11.

## 4. Example developer journey

A developer adds a project named `polypulse`. Example settings:

| Setting | Example |
|---|---|
| GitHub repository | irascible776/polypulse |
| Production branch | main |
| Dockerfile | ./Dockerfile |
| Container port | 8000 |
| Ready endpoint | /health or /ready |
| CPU limit | 500m (0.5 core) |
| Memory limit | 512 MiB |
| Auto deployments | Enabled |
| PR previews | Enabled |
| Environment | DATABASE_URL and API_KEY (secret references) |
| Production URL | polypulse.apps.example.com |

An example of registration only. PolyPulse includes ingestion workers and databases, so the full application may require multi-container support that is outside the initial scope. Use a small stateless demo HTTP API first. Later deploy the PolyPulse API component or a deliberately adapted application with externally reachable dependencies.

The developer pushes a commit. GitHub Actions tests and builds an image, publishes it, and sends trusted build metadata to GhostShip. The backend validates the request and queues an operation. The worker applies the Kubernetes deployment, waits for a successful rollout, records the active image digest and exposes the URL. On subsequent pushes, successful images update the environment. An unhealthy update triggers a rollback to the retained healthy revision. Live logs and metrics show what happened.

## 5. Feature inventory

IDs below are canonical for the handoff. The later SDE discussion used F1–F8 to discuss engineering improvements. Those are mapped in Section 6. Priorities are proposals that keep the project achievable.

| ID | Feature | Scope |
|---|---|---|
| F01 | Project and environment dashboard | MVP |
| F02 | GitHub repository integration | MVP |
| F03 | CI/CD with GitHub Actions, Docker and GHCR | MVP |
| F04 | Kubernetes orchestration | MVP |
| F05 | Automatic hostname routing and TLS | MVP locally, public DNS/TLS for cloud demo |
| F06 | Health checks, rolling updates, automatic rollback | MVP |
| F07 | Deployment events and live application logs | MVP |
| F08 | Monitoring with Prometheus and Grafana | MVP (basic), extend later |
| F09 | Reproducible cloud infrastructure via Terraform | Cloud demonstration |
| F10 | Deployment history and manual rollback | MVP |
| F11 | Pull request preview environments | Next |
| F12 | Ghost Mode hibernation and wake-up | Next |
| F13 | Resource management and capacity admission | MVP basic, extend later |
| F14 | Persistent concurrent job queue and reliability engine | MVP basic, harden incrementally |
| F15 | Desired-state reconciliation and drift detection | MVP recovery, next for drift reporting |
| F16 | Horizontal autoscaling | Next |
| F17 | Centralised long-term logs and alerts | Optional |
| F18 | Advanced placement scheduler, multi-cluster control | Future |

### F01 — Dashboard and administrative operations

List projects, environments, deployment state, current version, last change, URL, CPU/RAM metrics and configured limits. Detail view exposes deploy, restart, stop, redeploy/rollback, delete, logs, configuration and deployment history. Show real state from API and monitoring data, with unknown/unavailable values distinctly labelled. Avoid fictitious usage numbers.

Start with a single login or operator identity and project ownership checks. Add a fuller role system only if needed. Provide clear progress such as queued, validating, deploying, verifying, active, failed and rollback in progress. Separate app state (running, stopped, sleeping, waking, deleting, degraded) from individual deployment attempt state.

### F02–F03 — GitHub and CI/CD

Register a trusted repository and branch, Dockerfile path/build context, test commands (defined in repository workflow), package name, container port and readiness endpoint. Handle pushes and successful build completion. Allow manual deployment of an existing approved image digest. Retain repository ID and commit SHA. Verify webhook authentication and duplicate delivery IDs. Obtain immutable image digest as part of a verified build result. PR workflow events are introduced with F11.

GitHub Actions executes builds. GhostShip executes continuous delivery and decides what may run. Use GitHub-hosted runners for trusted builds. The platform owns the deployment workflow, lifecycle, readiness policy, queue, retries, rollback and state, so it is meaningful SDE work rather than just a workflow launcher.

### F04–F05 — Container orchestration and routing

Build OCI images with Docker. Run them as Kubernetes Pods under Deployments using K3s. Generate or apply a Kubernetes Deployment, Service, Ingress, ConfigMaps and Secrets for each environment. Use namespaces to scope resources and distinguish previews. Configure requests and limits, readiness/liveness/startup checks, resource quotas and security restrictions.

Example hostnames are `polypulse.apps.example.com`, `ecotone.apps.example.com`, and `polypulse-pr42.apps.example.com`. Traefik routes requests to the corresponding Kubernetes Service, which discovers ready Pods. Use local hostnames or Host headers during development and Cloudflare wildcard DNS plus HTTPS via cert-manager for cloud. A purchased domain may cost money, so use an existing domain or an approved alternative.

### F06 and F10 — Safe version changes

A release is an immutable image digest plus a versioned runtime configuration. Retain the last known healthy version until a new release is verified. Use rolling updates with readiness checks, spare capacity and a bounded timeout. If the first deployment fails, show the logs and failure. If a later deployment fails, initiate a rollback and verify it, recording whether it succeeded. Offer manual rollback to a retained version as a new deployment attempt. Keep old images available in the registry; a DB migration or external state change requires separate compatibility planning.

Do not promise zero downtime from the design alone. Measure successful requests, failures and latency while rolling out a healthy or deliberately unhealthy revision. Kubernetes can report a stalled rollout. GhostShip must make the rollback decision and handle races.

### F07 and F17 — Logs and incident visibility

- GitHub Actions run link for build logs; build summary in the deployment record.
- Persist structured lifecycle events such as job claimed, image validated, rollout started, readiness failed, rollback completed.
- Fetch current or previous Kubernetes container logs and bounded live streams using SSE from API to browser.
- Choose pod and container, show timestamp/sequence and event severity, and support basic filters.
- Persist deployment history; do not imply pod logs survive pod deletion unless log aggregation was implemented.
- Optional Loki for durable central log storage, Alertmanager for alert routing, basic runbooks for incident response.

### F08 — Monitoring and observability

Prometheus scrapes GhostShip process metrics, Kubernetes resource and state metrics, and Traefik request metrics. Grafana dashboards show CPU, memory, request rate, HTTP 5xx, latency, restarts, availability, queue depth, deployment duration, rollout outcomes and wake-up time. The platform fetches relevant aggregate metrics for the dashboard. Use meaningful counters and histograms with bounded label cardinality. Set up alerts later or as a modest optional enhancement.

### F09 — AWS and Infrastructure as Code

Develop and test locally first. Prepare Terraform for a single Linux EC2 server, VPC, subnet, route table, internet gateway, security groups, IAM role if needed, EBS storage and optional static IP. Cloud-init and Bash bootstrap K3s and OS dependencies. Install GhostShip and its observation stack via Kubernetes/Helm. No managed EKS, RDS or paid load balancer required for the first demo.

AWS is a planned demonstration, conditional on account eligibility, access and budget. Prior discussion noted that eligible new AWS accounts may have credits and a time-limited Free plan. AWS Educate labs are for learning and may lack permanent hosting or required permissions. Verify up-to-date terms, remaining credits, permitted instance types, quotas and region-specific costs before provisioning. Free credits are finite, a domain is optional, and EBS, public IPv4, data transfer and retained resources can incur costs.

### F11 — Automatic PR previews

Only approved same-repository PRs at first. On open/reopen/update, validate that PR remains open and GitHub build matches current head. Use a separate environment name and namespace, unique hostname, CPU/RAM limits, separate secrets (never production secrets by default), version history and log view. Delete resources and routing when PR closes. Support a small configurable cap, initially two previews per project. A closure tombstone and generation check prevent a delayed build from recreating a closed preview.

### F12 — Ghost Mode

Opt-in for eligible stateless web apps with fixed replica policy. An idle app scales to zero after a configured interval, e.g. 30 minutes (shorter in a demo). A wake-up gateway detects a request for an idle route, requests one wake operation, coordinates concurrent requests, waits for ready Pods and restores service. Begin with a browser wake page plus retry responses (HTTP 503 with Retry-After for API clients when unavailable). Do not silently replay non-idempotent requests. Measure cold-start duration and actual workload memory reclaimed.

Exclude continuous workers, scheduled tasks, stateful workloads, production webhooks requiring immediate responses and persistent WebSocket/streaming workloads until we can safely account for their traffic. Prefer explicit opt-in. Do not hibernate during rollout, manual stop, active requests or connections. If metrics are stale, do not sleep. HPA and sleeping policy are mutually exclusive initially. Scaling down containers frees host capacity but does not lower the bill of an EC2 server still running.

### F13 and F16 — Capacity and autoscaling

Use conservative resource requests/limits, quotas, workload counts and an upper bound on deployments. Include platform and monitoring overhead plus rollout surge headroom when admitting apps. Kubernetes schedules Pods; GhostShip checks application policy and capacity before asking Kubernetes to place them. Manually configure replica count, and later let operators enable CPU-based HPA (min, max, CPU utilisation target; metrics-server and CPU requests required). Allow traffic-based autoscaling later using Prometheus if useful. Do not overwrite HPA-managed replicas with reconciliation.

Illustrative allocation on an 8 GB server: reserve 1 GB for platform, 1.5 GB for monitoring, 1 GB each for two applications, 1 GB for previews, and 2.5 GB for OS and headroom. These are planning examples, not measurements.

### F14–F15 — Reliability, queue and reconciliation

Implement a PostgreSQL-backed job queue, independent API and worker processes, row-level locking and sequential mutation per environment. Deduplicate webhook deliveries and logical build/deployment keys. Use job leases, heartbeats, bounded retries, terminal failures (dead-letter status), persisted progress and deterministic resource names. Reject stale builds and enforce deployment generations. A periodic reconciler compares desired database state against actual Kubernetes resources and fixes manageable drift, resumes operations or surfaces faults. Keep control plane and app lifecycles separate.

Crash cases include worker death after creating Kubernetes resources but before writing DB, duplicate delivery after acknowledgement, two concurrent releases, failed health probes, PR closure while an image is being built, missing resources, old worker attempting a stale change, DB unavailable, and full cluster capacity.

### F18 — Deferred scope

A custom resource scheduler can compare round-robin, least-allocated, best-fit and priority policies for selecting a cluster or server. Kubernetes already places pods. Do not implement another pod scheduler for the single-node MVP. Multi-region and multi-cloud deployment, billing, automatic framework detection/buildpacks, fully managed databases, public arbitrary-code hosting, full GitHub App installation, AI-assisted provisioning, ArgoCD-managed workloads, blue-green/canary rollouts, predictive scaling, transparent request buffering, multi-container application manifests and durable tenant log aggregation remain possible extensions. A small auxiliary ArgoCD/GitOps demo may be added separately if useful.

## 6. SDE discussion crosswalk

| Additional engineering feature discussed | Canonical ID |
|---|---|
| Distributed deployment queue, producer-consumer, locks, leases, prioritisation, dead-letter jobs | F14 |
| Intelligent resource scheduler and placement algorithms | F13, F18 |
| Zero-downtime deployment (testable goal) | F06 |
| Automatic state reconciliation | F15 |
| Single-flight application wake-up | F12 |
| Automatic horizontal scaling | F16 |
| Centralised log aggregation and live streaming | F07, F17 |
| Infrastructure drift detection | F15 |

See ENGINEERING_CONCEPTS.md for the full concept map, implementation notes, alternatives, interview questions and testing links.

## 7. Technology stack

| Layer | Proposed choice | Reason |
|---|---|---|
| Frontend | Next.js, TypeScript, Tailwind CSS, shadcn/ui | Familiar stack, management forms, tables and real-time states |
| API/control plane | Python, FastAPI | Familiar from PolyPulse; typed API, automation and Kubernetes clients |
| DB access | SQLAlchemy + Alembic | Transactions, schema migrations and consistency |
| Persistent state | PostgreSQL | Related records, row locks, queue claims, unique constraints, transactions |
| Queue/worker | Python + PostgreSQL | Durable jobs without separate broker initially |
| Live updates | Server-Sent Events | One-way event/log streaming to browser |
| Build | Docker CLI / Buildx, GitHub Actions | Reproducible images on CI |
| Registry | GitHub Container Registry (GHCR) | Versioned image artefacts; use digest addressing |
| Orchestration | Kubernetes via K3s; k3d locally | Same deployment model on laptop and EC2 |
| Runtime | containerd in default K3s | Runs OCI container images built using Docker |
| External traffic | Traefik, Kubernetes Ingress and Service | Host-based routing and traffic to ready replicas |
| DNS and TLS | Cloudflare DNS, cert-manager, Let's Encrypt | Wildcard hostnames and certificate lifecycle |
| Deployment packages | Helm | Reusable GhostShip and monitoring charts; workload resources via Kubernetes API |
| Cloud and IaC | AWS EC2, VPC, IAM, EBS, security groups, Terraform | Reproducible infrastructure, exposure to cloud operations |
| Bootstrap | Linux, cloud-init, Bash, Python | Infrastructure automation |
| Metrics | Prometheus, Grafana; metrics-server for HPA | Resource and HTTP monitoring, operational dashboards |
| Testing | Pytest, k6, CI | Integration, failure injection, load and rollout tests |

Use Docker for image packaging regardless of whether K3s uses containerd. No Redis by default. A PostgreSQL job table can support the initial workload. Redis or another broker is an option if measured job contention, throughput or distribution justifies the extra dependency. No microservice decomposition until warranted.

## 8. User-visible acceptance path

A convincing portfolio demo should show, in order:

1. A clean local cluster and dashboard start from documented commands.
2. Register a small trusted Dockerised application with limits and readiness endpoint.
3. Deploy an immutable image and visit its URL.
4. Push code through GitHub Actions and show a successful automatic deployment.
5. Deploy a deliberately broken revision, show health failure and confirmed recovery.
6. View concurrent deployment jobs, application logs and Prometheus/Grafana metrics.
7. Restart a worker during a controlled deployment and demonstrate recovery.
8. Reproduce the platform on a cloud host with Terraform, subject to budget/access.
9. Open two PRs, verify distinct routes, update one and close it.
10. Let an eligible idle app sleep and then wake it once under concurrent traffic; show measured memory and cold start.
11. Enable CPU-based autoscaling on a separate eligible app and measure scale behaviour.

Steps 1–7 constitute strong local core evidence. Steps 8–11 form the intended portfolio extension. If the user needs a shorter delivery, prioritise genuine working evidence.

## 9. Alignment with Clear's Infrastructure (DevOps) Engineering Intern JD

The supplied JD emphasises cloud infrastructure operations, AWS/OCI, CI/CD and GitOps, Docker/Kubernetes/Helm, monitoring, alerts/runbooks, Python/Shell automation, Infrastructure as Code and centralised infrastructure self-service.

| JD area | GhostShip application |
|---|---|
| Linux and command line | Local cluster and EC2 bootstrapping, process/log/network debugging |
| TCP/IP, DNS, HTTP/HTTPS, ports | Browser to DNS/Ingress/Service/Pods; security groups, TLS |
| Git and CI/CD | GitHub Actions test/build/publish; webhooks, release control |
| Docker | Dockerfiles, immutable images, registry, container limits |
| Kubernetes | Pods, Deployments, Services, namespaces, Ingress, probes, HPA, RBAC |
| Helm | Package platform/monitoring installation |
| AWS | EC2, VPC, IAM, EBS, network/operations and costs |
| Terraform / IaC | Reproducible infra plan/apply/destroy |
| Monitoring | Prometheus, Grafana, runbooks, incident detection/recovery |
| Programming / automation | Python API and worker, Bash/cloud-init |
| Self-service | Centralised project and deployment control plane |
| GitOps / ArgoCD | Study and future controlled integration; no current claim |
| AI-enabled automation / geo data centers | Future expansion; not required for the initial project |
| AWS S3 / CloudWatch / OCI | Useful exposure in JD; optional examples or later work only |

## 10. CV context and draft bullets

These are the last proposed in-progress SDE + DevOps points from the conversation. Preserve them as planned scope and target figures only.

**GhostShip – Automated Cloud Deployment & Infrastructure Platform (In Progress)**

- Engineering a centralised deployment platform using Docker, Kubernetes and GitHub Actions, with concurrent deployment workers and automated CI/CD targeting 70% lower manual deployment time.
- Automating AWS infrastructure using Terraform and Python, implementing health-based rollbacks, rolling updates and state reconciliation targeting under 30s deployment recovery.
- Building real-time monitoring using Prometheus and Grafana, with horizontal scaling, concurrency-controlled application wake-up and idle workload hibernation targeting 60% lower memory usage.

The user preferred simpler, defensible terms. Keep later bullets succinct. Replace target numbers with measured results and only list technologies used. Earlier simpler version omitted concurrency and included Bash, DNS, health checks and CPU/RAM monitoring.

## 11. Decision register

These decisions were made or recommended in ChatGPT. A new Codex session should confirm unresolved material choices before implementing dependent features. Proceed with independent local planning without blocking on distant future choices.

| ID | Decision | Status / proposed answer |
|---|---|---|
| D01 | Project choice | Chosen GhostShip |
| D02 | Portfolio goal | Chosen strong SDE and DevOps, realistic single developer scope |
| D03 | Deployment inputs | Proposed option B: Dockerfile repo plus approved existing image. A (image only) first vertical slice. C (automatic framework detection) deferred |
| D04 | Workload topology | Open; recommend single stateless HTTP app per environment, external DB allowed, no managed DB/compose orchestration initially |
| D05 | Runtime | Proposed K3s from day one, k3d locally, Docker builds |
| D06 | User/trust model | Proposed one operator and allowlisted repositories/images; no arbitrary external users |
| D07 | Language/data | Proposed Next.js, FastAPI, PostgreSQL, SQLAlchemy, Alembic |
| D08 | Queue | Proposed persistent PostgreSQL jobs and separate workers; no Redis at start |
| D09 | Git build authentication | Open implementation detail. Recommend per-repository authenticated callback carrying digest + signed webhook/authoritative GitHub verification; consider OIDC later |
| D10 | Registry | Proposed GHCR public demo packages anonymously pulled or private package read-only credentials; verify permissions |
| D11 | Route | Proposed Traefik Ingress and wildcard DNS when domain available; local Host header or local DNS |
| D12 | Deployment strategy | Proposed health-checked rolling update + verified rollback |
| D13 | Public cloud | Planned AWS EC2 via Terraform, conditional on budget and credentials |
| D14 | Ghost Mode | Proposed opt-in GET/HEAD wake, retry page/503, no automatic non-idempotent replay |
| D15 | Autoscaling coexistence | Proposed mutually exclusive HPA or hibernation in first version |
| D16 | Preview | Proposed same-repo trusted code, two concurrent previews initially, close-event cleanup |
| D17 | Operation timing | Open defaults; lease, readiness timeout, retries, idle threshold and retention should be configurable and tested |
| D18 | Helm/ArgoCD | Helm for installs initially. ArgoCD optional future separate authority |
| D19 | Demo app | Small stateless versioned fixture first, later deploy a suitable component of a portfolio app |
| D20 | Secret policy | Open deployment-specific keys/storage approach; use Kubernetes Secret references and encrypted DB fields if necessary, no secrets in Git or logs |

## 12. Non-functional requirements

The system must be auditable, recoverable after worker/server restarts, predictable under concurrent requests, and simple for a solo maintainer. API requests return quickly after durable job submission, while asynchronous workers handle long-running operations. Record failures and make recovery explicit. Prevent stale jobs or deleted previews from becoming active. Authenticate control plane mutations and restrict access to infrastructure. Persist essential metadata across restarts. Retain enough operational evidence for interview claims.

Single-EC2 deployment introduces a single point of failure and limited capacity. Kubernetes can restart pods and help with rolling availability but cannot survive loss of the only node without restored infrastructure and backed-up data. Multi-node HA is future work.
