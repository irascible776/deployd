# GhostShip | Planning conversation record

**Recorded for handoff on 19 December 2026.** This file preserves the sequence, user wording, key assistant excerpts and substantive content of the available project discussion. Long assistant answers are organised below, with the complete technical detail carried into PROJECT_SPEC.md, ARCHITECTURE.md, ENGINEERING_CONCEPTS.md, IMPLEMENTATION_PLAN.md and TESTING_BENCHMARKS.md. It is a faithful planning record, not a native or exact byte-for-byte transcript. Interactive diagrams and cards have been converted to textual examples and Markdown/Mermaid in the companion files. Personal identifiers from the original CV discussion are omitted.

## 1. Why we wanted a new project

Utkarsh shared two CVs (SDE and AI) and Clear's Infrastructure (DevOps) Engineering Intern job description. He asked:

> honestly tell -
> 1 - which cv better for this role
> 2 - the cv that u chose, whats its relavance for this role out of 10 actually
> 3 - if i should add some new projects to the cv u chose and replace any project from it

Assistant recommendation: use the SDE CV (subjective fit 6.5/10 vs 5/10 for AI CV). PolyPulse demonstrates sharding, parallel workers, horizontal scaling and HAProxy and is stronger for infrastructure than AgriTech Pro. Ecotone adds gateway and worker failover, recovery and health checks. XIndia adds real production app experience with Redis, Cloudflare, S3-compatible storage and access control. Keep PolyPulse and Ecotone. Replace NexusRAG with a dedicated DevOps project on the DevOps CV.

The JD's gaps in the CV were Linux/Shell, Kubernetes/Helm, Terraform, GitHub Actions/ArgoCD, Prometheus/Grafana, and stronger hands-on cloud and deployment evidence. The job descriptions also included AWS cloud operations, EC2/S3/IAM/VPC/CloudWatch, DNS, security groups, incident response/runbooks, AI-enabled self-service and centralised control plane for geographically distributed infrastructure.

The assistant had examined the connected PolyPulse repository and observed Docker Compose profiles, two databases/API replicas, HAProxy DNS and /ready checks, PostgreSQL health and restart policies. Ecotone README documented gateway/worker deployment and health checks. Suggested CV change (based on configured files, not assumed runtime outcomes):

> Configured Docker Compose for a multi-container architecture with two PostgreSQL shards, two FastAPI replicas and HAProxy load balancing, incorporating automated health checks, Docker DNS resolution and container restart policies.

Suggested single new infrastructure project to cover deploy automation, IaC, monitoring, Kubernetes and rollback. Estimated 7.5/10 fit if existing infra work were better highlighted, and 8.5–9/10 after a completed focused project. Scores were subjective, not shortlist odds. This led to the project topic discussion.

## 2. Brainstorming

Utkarsh:

> help me find a topic for it, a good one, unique nd interesting topic

Initial project proposals:

| Idea | Main functionality |
|---|---|
| Blackout | DevOps incident simulation platform with real sandbox/fault scenarios and recovery scoring |
| Atlas | Multi-region infrastructure self-service, cost/region/resource/deploy controls |
| Phoenix | Detect failures and bounded automated recovery, audit and escalation |
| TimeMachine | Record infrastructure events and state; replay incident timeline |
| Canary | Progressive rollout with error/latency analysis and rollback |

The initial recommendation was Blackout, with potential autopilot comparison by MTTD, MTTR, success rate, availability and provisioning time. Atlas was most direct for JD self-service. User asked:

> give more

More ideas:

| Idea | Main functionality |
|---|---|
| GhostShip | Temporary PR deployments with isolated URLs, deployment automation and idle hibernation |
| LastStand | Simulate multi-region outages and visualise failover |
| CloudZero | Resource utilisation and cloud cost recommendations |
| Relay | Move live apps and state across regions, verify continuity |
| RescuePoint | Automated isolated backup restoration and disaster recovery validation |
| Stampede / FlashSale | Traffic surge handling, waiting rooms, scaling and graceful degradation |
| Chronos | Predictive autoscaling compared with reactive and static capacity |
| SkyLab | Browser-based Linux development workspaces using containers |
| CarbonShift | Cost/energy/carbon-aware batch workload scheduling |
| OneClick | Natural-language infrastructure provisioning plans |
| TraceBack | Observability/root-cause analysis across logs, metrics, traces and events |
| CloudArena | Competitive infrastructure challenges under resource budgets |

Assistant had recommended a combined Blackout-style platform. That was too ambitious for the user's practical constraints.

## 3. User corrected the scope

Utkarsh:

> my friend, dont let ur hopes go too high, we need a project that is actually doable, blackout will need to have multiple scenarios and challenges right, and its only about the sde concepts in the challenge, it itself doesnt use devops concepts mentioned in the jd, docker, cloud, etc
>
> ghostship - like a mini vercel or mini render?
>
> flashsale - its jsut an sde project that focuses on robust data consistency and availability ?
>
> skylab - like a virtual machine on the browser? that runs termina only or like an editor too??
>
> traceback - couldbe useful butif it only checks latencies between requests and doesnt use devops concepts,then its an sde project right, and not a devops

Assistant re-evaluated.

- Blackout could use actual Kubernetes sandboxes, but scenario engine, challenges, verification, UI and scoring create excessive scope. Defer.
- GhostShip is essentially a mini Render with automated deployments and previews. Start with trusted Dockerfile repositories on one VM. GitHub push/PR → Actions tests → Docker build → registry → runtime deploy → health checks → preview URL and monitoring.
- FlashSale mostly demonstrates race conditions, overselling, queueing, data consistency and backend availability. It could demonstrate autoscaling and observability but overlaps existing PolyPulse experience. Defer.
- SkyLab could use Linux containers with xterm.js, WebSockets, Monaco editor, file browser and persistent volumes, rather than full VMs. Useful OS, process, multi-tenancy and resource lifecycle work, but arbitrary code isolation makes it harder. Restrict trusted users if built.
- TraceBack would be a useful observability/SRE project if it collects Kubernetes events, CPU/RAM, restarts, deployment history, logs, Prometheus/Grafana and OpenTelemetry traces rather than simple request timings. Useful but narrower JD coverage.

The revised rough ratings were GhostShip feasibility 9/10 and JD fit 10/10; SkyLab feasibility 7/10 and JD fit 9/10; TraceBack feasibility 7/10 and JD fit 8/10; FlashSale feasibility 8/10 and JD fit 6/10; Blackout feasibility 4/10 and JD fit 8/10. Ratings were subjective based on scoped MVP.

Assistant:

> GhostShip — Self-hosted deployment platform with automatic environment hibernation

Proposed features:
- Connect GitHub repo.
- Automatically build/deploy apps.
- Preview environments for PRs.
- Monitor infrastructure usage.
- Roll back failed deployments.
- Suspend inactive apps.
- Wake sleeping apps on request.
- Destroy previews on PR close.

At that point the suggested phases were Docker deploy → CI/CD → routing → AWS/Terraform → monitoring/rollback → hibernation → Kubernetes. The later detailed design revised this to K3s from the beginning to avoid writing two separate deployment engines.

## 4. SDE value of the shortlist

Utkarsh:

> both of them also stand good for sde too right?

Assistant: yes, both GhostShip and SkyLab have strong systems/backend relevance. GhostShip involves asynchronous job queues, concurrent deployments, reverse proxies, dynamic routing, real-time logs, state machines, idempotency/retry, DB design, resource scheduling, failure recovery and container lifecycle. SkyLab involves processes, filesystems, CPU/memory, isolation, browser terminal/PTY, sockets, file sync, persistence, sessions, multi-tenancy and scheduling.

GhostShip interview examples:
- What happens if two deployments are triggered simultaneously?
- What if a deployment worker crashes midway?
- How do you prevent an older deployment from overwriting a newer deployment?
- How do you implement zero-downtime deployments?
- How would you scale from 100 applications to 10,000?

SkyLab gives OS and interactive demo breadth. GhostShip fills the largest infrastructure gap, is more feasible and directly relevant for the JD. Assistant caveat:

> The important thing is that you build the deployment orchestration logic yourself. If GhostShip is just a UI that triggers predefined GitHub Actions workflows, its SDE value drops considerably.

## 5. GhostShip chosen

Utkarsh:

> alright, ghost ship it is, tell me the features, tech stack, architecture details now, we will finalsie all points in this chat then makea doc/report and transfer to codex

Assistant opened with:

> GhostShip is a self-hosted cloud deployment platform that automates application deployment, infrastructure provisioning, preview environments, monitoring and resource management.

It is a lightweight Render/Vercel-like platform. Automate provisioning Linux/networking, containerisation, reverse proxy, pipeline, DNS/HTTPS, monitoring and deployment recovery.

### The detailed 15-section design from that answer

**1. Overview and problem.** Centralised developer dashboard for deployment and infrastructure management.

**2. Example journey.** Register PolyPulse (repo irascible776/polypulse), main branch, Dockerfile, port 8000, /health, 512 MB, 0.5 CPU, auto deploy, PR previews, DB/API secret settings. Deploy progresses through repository validation, tests, build, publish, deployment, health verification, routing and Running. URL example polypulse.apps.example.com. Subsequent pushes deploy; bad release restores prior healthy version. The technical specification further clarifies the initial app contract and uses simple demo fixture first because the full PolyPulse application includes worker and DB infrastructure.

**3. Core features F1–F10 from the original detailed answer.**

| Original ID | Description |
|---|---|
| F1 | Centralised dashboard: create, deploy, restart, stop, delete, roll back, metrics/logs, env vars |
| F2 | GitHub repository, configured branch, webhooks, commit tracking, PR lifecycle; trusted repos and reusable workflow first |
| F3 | GitHub Actions test/build/push to GHCR; GhostShip owns actual continuous deployment and health verification |
| F4 | Kubernetes/K3s orchestration from the beginning; replicas, resource limits, health probes, restart, cleanup. Docker builds images and K3s normally runs via containerd |
| F5 | Automatic subdomain routing via Cloudflare DNS, wildcard DNS, Traefik, Ingress, optional cert-manager/Let's Encrypt TLS |
| F6 | Readiness-based rolling update, previous healthy version, bounded verification and automatic rollback; verify recovery and record failure |
| F7 | Build logs, lifecycle logs, live Pod logs, restart/health information, filters and SSE |
| F8 | Prometheus/Grafana CPU/RAM/request rate/errors/P95/restarts/deployment duration/availability, Traefik and Kubernetes metrics; optional Alertmanager |
| F9 | Terraform VPC, subnet/routing, EC2, security groups, IAM, storage, optional static IP; Bash/cloud-init readiness |
| F10 | Deployment history with commit, version, status, duration; rollback by immutable image digest |

Original illustrative dashboard rows: PolyPulse Running 23% CPU 312 MB v12; Ecotone Running 41% CPU 486 MB v8; NexusRAG Sleeping v5; Demo API Failed v3. These were examples, not measured usage. Example deployment history v14 failed 42s, v13 active 31s, v12 superseded 28s also illustrative, not measured.

**4. Differentiating features F11–F14.**
- F11 PR environments: automatic independent deployment, unique routes, limits, config/logs and cleanup. Restrict to trusted same-repo branches, no prod credentials, cap of two previews initially.
- F12 Ghost Mode: idle threshold example 30 minutes, scale replicas to zero, wake on request. Coordinate concurrent wakes, prevent multiple starts, avoid sleep during active connections, measure cold start. Start wake page for browser; transparent buffering later. Exclude continuously running jobs. Memory/CPU freed without immediate savings on fixed EC2.
- F13 resource management: admission based on configured headroom. Example 8 GB server with 1 GB platform, 1.5 GB monitoring, 1 GB PolyPulse, 1 GB Ecotone, 1 GB previews, 2.5 GB headroom. Example only.
- F14 reliability: dedupe webhooks, serialize updates, discard stale deployments, recover crashed worker, rollback bad update, cancel/cleanup closed PR, reject capacity shortage, reconcile DB and Kubernetes.

**5. Stack.** Next.js/TypeScript/Tailwind/shadcn; FastAPI/Python; SQLAlchemy/Alembic/PostgreSQL; PostgreSQL job queue and Python workers; SSE; Docker; GHCR; Kubernetes/K3s; Traefik; Cloudflare DNS; cert-manager; GitHub Actions and GhostShip; AWS EC2; Terraform; Bash/Python/cloud-init; Prometheus/Grafana; Pytest/k6; Helm. Chose familiar FastAPI and relational DB semantics; PostgreSQL queue with FOR UPDATE SKIP LOCKED and leases initially, Redis only when needed.

**6. System design.** Modular monolith + independent background worker. Control plane owns desired state, integration, policies and API. Deployment worker owns jobs, validation, Kubernetes operations, verification, retry, rollback, cleanup and reconciliation. Runtime per app uses Deployment, Pod, Service, Ingress, ConfigMap, Secret, NetworkPolicy and resources. Browser → DNS → Traefik → service → pods. Prometheus collects resource/app/proxy/platform metrics → Grafana and dashboard. Diagrams reproduced in ARCHITECTURE.md.

**7. Backend modules.** Auth, Projects, GitHub, Deployments, Orchestrator, Routing, Jobs, Resources, Monitoring, Logs, Hibernation, Reconciliation.

**8. Database.** Users, Projects, Environments, Builds, Deployments, Deployment Events, Jobs, Domains, Environment Variables, Webhook Events, Audit Logs. Project owns envs and builds, env receives deployments, build supplies image, env exposes domains/vars, deploy records events and schedules jobs. Metrics in Prometheus. Detailed schema refined in ARCHITECTURE.md with a revision entity and generation/lease fields.

**9. Complete deploy workflow.** GitHub tests and publishes; verified event → API → DB persist job → worker claim, capacity/current commit check → K8s apply → observe readiness → active or rollback. State machine queued, validating, deploying, verifying, active, rejected, failed, rolling back, rolled back, rollback failed, superseded, cancelled. First deployment failure has no prior release. See ARCHITECTURE.md for expanded handling.

**10. Cloud.** Single AWS EC2 host in VPC behind security group/public address. K3s runs Traefik, control plane, DB, workloads and monitoring. Local k3d first, Docker builds, local hostname, PostgreSQL, monitoring; cloud Terraform and persistent storage. Prior suggested 4 vCPU/8 GB RAM for demo, measure actual fit. No permanent AWS usage needed.

**11. Security.** Verify HMAC signature and delivery IDs, allow known repositories/workflows; RBAC, non-root workloads, no privileged containers/host mounts, quotas, separation, encryption and redaction, audits. Trusted self-hosted app deployment, no public untrusted workloads initially.

**12. Own contribution.** Image deployment/versioning, Kubernetes lifecycle workflow, event processing and release decisions, route generation, persistent job consistency, resource policy, IaC, custom dashboards. Core contribution is deployment engine and lifecycle management.

**13. Roadmap.** Local cluster/API/DB, deploy images, routing/management, GitHub CI/CD, health/history/rollback, dashboard/logs, monitoring, AWS/Terraform, PR previews, Ghost Mode, tests. Postpone multi-region/cloud, AI, billing, framework detection, managed DBs, arbitrary public hosting, ArgoCD and microservices. ArgoCD could later have a separate resource ownership model.

**14. Benchmark list.** Deployment latency, push-to-live, rollback time, availability, cold start, memory savings, concurrent deployments, preview creation time, failure recovery and webhook idempotency. Use measured results.

**15. Decisions.** Proposed single owner, self-hosted mini Render, Dockerfile HTTP apps plus existing images (Option B vs A images only and C automatic framework detection), FastAPI, Next.js, PostgreSQL, K3s, AWS/Terraform, Ghost Mode + previews, rolling updates, modular monolith + worker. Open question on multi-container support. Architecture and project spec carry the proposed answer and explicitly separate unconfirmed choices.

## 6. CV points and benchmark requests

Utkarsh:

> alright, yk what, i need to fill this form, 
> make up bulle tpoints for this proejct i will replace the nexus rag project with it, use the devops terms as u said in the jd
> make up normal metrics, generic if possible, we will replace them with real metrics and points later
> give me 3 points

Assistant gave three in-progress bullets and separate targets: 70% lower manual deployment time, under 30s recovery, 60% lower idle workload memory. Explained that proposed targets are not actual results.

Utkarsh:

> give points with these benchmarks dude

Assistant included target phrasing within all three points. Utkarsh:

> use simple terms, that we will use in this project and will be easy to defend

Assistant's simplified answer:

> **GhostShip – Automated Cloud Deployment Platform (In Progress)**
>
> - Developing a self-service deployment platform using Docker, Kubernetes and GitHub Actions, automating CI/CD pipelines with a target of 70% reduction in manual deployment time.
> - Automating AWS EC2 infrastructure provisioning using Terraform, Python and Bash; implementing DNS routing, health checks and automatic rollbacks targeting under 30s recovery.
> - Integrating Prometheus and Grafana for real-time CPU, memory and application health monitoring, with automatic hibernation of idle containers targeting 60% lower memory usage.
>
> All three benchmarks are proposed targets, not measured results. The technologies and features are within our planned implementation scope.

The tests document specifies how to replace them with real evidence. Do not treat them as accomplished metrics.

## 7. Cloud affordability

Utkarsh:

> are u sure we will use aws? is it free to use for students and devs?

Assistant explained eligibility-dependent AWS Free Tier/credits and AWS Educate labs, local development at zero cloud cost, public GHCR/open-source local stack, Terraform and single EC2 demonstration rather than EKS/RDS/paid managed load balancer. Earlier answer cited eligible new customers' time-limited AWS Free plan and potential credits, and cautioned eligibility varies. Current terms and sufficient budget must be checked at actual deployment. Cloud is planned, not a guaranteed free deployment. Essential AWS services discussed: EC2, VPC, IAM, security groups, EBS. Optional custom domain generally costs money.

Assistant recommended preserving AWS and Terraform in planned scope; cloud-independent architecture runs on compatible Linux, local testing first. Do not make cloud account or budget a prerequisite to code the local MVP.

## 8. User requested additional SDE concepts

Utkarsh:

> we need to add sde concepts, what sde points are currently in it and what other feature can beadded

Assistant enumerated concepts already present in the plan: concurrency, asynchronous jobs, DB transactions, idempotency, state machines, fault tolerance, reverse proxy, load balancing, resource allocation, networking, event-driven architecture, real-time SSE, auth/RBAC, database locking, horizontal scaling and DB↔K8s data consistency.

Assistant proposed eight additional feature areas. These IDs refer to that later answer, not the original F1–F14 feature list. They are all consolidated into the canonical IDs in PROJECT_SPEC.md.

| Additional feature | Engineering details / decision |
|---|---|
| F1 Distributed deployment queue | Producer-consumer, multiple Python workers, Postgres row locking, prioritisation, retries, heartbeat, crash recovery, dead-letter. Definitely implement |
| F2 Intelligent resource scheduler | Round robin, least allocated, best fit, priority; three example servers with 8 GB each and 2/5/1 GB remaining, 4 GB request fits second. Kubernetes already schedules pods, initial admission only; custom placement later |
| F3 Zero-downtime deployments | Old version remains until new readiness; Kubernetes rolling update, custom rollback, load test availability. Blue-green/canary later |
| F4 Automatic state reconciliation | DB says deploying but Kubernetes already running after crash; compare desired/actual, recover missing resources, outdated state, orphaned previews, incomplete deletion. Core controller pattern |
| F5 Ghost Mode single-flight | 100 requests to sleeping app, acquire environment lock/create single logical wake, remaining callers wait/retry, verify ready. Benchmark cold start and memory, implement after core |
| F6 Automatic horizontal scaling | Kubernetes CPU HPA with min/max/target; example illustrative 200 req/s per replica, 250 req/s → 2 pods, 1,000 → 5 pods. Example is not measured capacity or the HPA algorithm. Request-based later |
| F7 Central logs | Kubernetes log streams, timestamps, filters, SSE; Loki optional for long-term aggregation |
| F8 Infrastructure drift | Compare DB vs infrastructure (replicas, memory and image); report/optionally repair. Reuse reconciliation, don't add separate conflicting controller |

Patterns identified: producer-consumer, state machine, controller, repository, strategy, adapter, retry with exponential backoff, single-flight, idempotency, health-check.

Assistant positioned GhostShip alongside XIndia (production full stack, caching, security), PolyPulse (sharded distributed data and consistency), Ecotone (distributed compute, worker recovery) and added infrastructure lifecycle management. Essential: control plane, CI/CD, AWS/Terraform subject to cost, queue, rolling updates/rollback, reconciliation, monitoring/logs. High priority next: PR previews, HPA, Ghost Mode. Drift reporting optional/basic, custom scheduler future.

Updated SDE + DevOps CV bullets:

> **GhostShip – Automated Cloud Deployment & Infrastructure Platform (In Progress)**
>
> - Engineering a centralised deployment platform using Docker, Kubernetes and GitHub Actions, with concurrent deployment workers and automated CI/CD targeting 70% lower manual deployment time.
> - Automating AWS infrastructure using Terraform and Python; implementing health-based rollbacks, rolling updates and state reconciliation targeting under 30s deployment recovery.
> - Building real-time monitoring using Prometheus and Grafana, with horizontal scaling, concurrency-controlled application wake-up and idle workload hibernation targeting 60% lower memory usage.

Core interview highlights selected: deployment orchestration, state reconciliation and Ghost Mode. All figures still targets.

## 9. Transfer request

Utkarsh:

> i want to transfe this chat as it is into codex (work) 
> is it possible?

Assistant explained using repository Markdown documents and a startup prompt so the next Codex session can recover project context. An exact thread migration was not established. Proposed CONVERSATION.md, PROJECT_SPEC.md and AGENTS.md first.

Utkarsh:

> it msut have info about all the sde concepts u mentioned, and the ones currently in use, hence all ocmpehensive info u gave in this chat

Assistant committed to:
- CONVERSATION.md — discussion/reasoning.
- PROJECT_SPEC.md — entire requirements and scope.
- ARCHITECTURE.md — HLD, LLD, DB, API, diagrams and workflows.
- ENGINEERING_CONCEPTS.md — every SDE/DevOps concept, explanation, application and trade-offs.
- IMPLEMENTATION_PLAN.md — dependencies, phases, acceptance criteria.
- TESTING_BENCHMARKS.md — failure cases, load tests, metrics targets and protocols.
- AGENTS.md — persistent repository guidance.

For each major engineering concept, explain what it means, why used, how applied, relevant alternative/trade-offs, failures and verifiable tests/interview answers. Develop locally first, avoid overengineering, implement core deployment orchestration, maintain modular architecture, test consistency and recovery, document design decisions, avoid invented metrics, distinguish planned/implemented/future.

Utkarsh:

> alright, lets do

This authorises preparation of the handoff bundle. Coding or cloud provisioning was not requested yet. Use README.md prompt to take up the design conversation in Codex. All substantive user preferences and technical concepts are incorporated into this bundle. The conversation record preserves the design evolution, including ideas intentionally deferred; do not mistake brainstormed alternatives for requested MVP features.
