# GhostShip repository guidance

## Context

GhostShip is Utkarsh's planned personal self-hosted cloud deployment platform, intended to be a strong and feasible portfolio project for backend SDE, DevOps, SRE and platform roles. The initial deliverable is a working local deployment engine for trusted Dockerised HTTP workloads, followed by a conditional AWS demonstration, PR previews, scale-to-zero and autoscaling.

Read README.md, CONVERSATION.md, PROJECT_SPEC.md, ARCHITECTURE.md, ENGINEERING_CONCEPTS.md, IMPLEMENTATION_PLAN.md and TESTING_BENCHMARKS.md as project context. The detailed docs are a planning baseline rather than proof of existing functionality. Inspect the repository and record any differences from the plan.

## Collaboration mode

When the owner requests planning or discussion, explain in simple English and settle material design choices. Do not start code or infrastructure changes merely because these planning docs exist. When the owner requests implementation, proceed through the applicable milestones and resolve routine coding decisions autonomously. Keep work feasible and keep the user informed of meaningful trade-offs, blockers and verified results. Respect more recent owner instructions and update obsolete project decisions when appropriate.

## Engineering principles

- Prefer a modular FastAPI monolith plus independently running Python worker processes from the same codebase, PostgreSQL and a Next.js UI.
- Reuse Kubernetes via local k3d/K3s and Docker-built OCI images. Kubernetes handles pod scheduling/rollouts; GhostShip owns deployment policy, intent, jobs, release history, rollback, reconciliation and application lifecycle.
- Implement durable producer-consumer jobs, idempotency, leases/heartbeats, per-environment serialization, current-intent generation checks, bounded retries and explicit state machines. Use constraints and transactions for DB invariants. Do not claim exactly-once side effects across DB and Kubernetes. Observe, reconcile and test.
- Use deterministic owned resource names, label/namespace guards and scoped API access. Keep cloud, registry and integration credentials out of code and logs. Use validated trusted repos/images and reject unauthorised builds. Treat forked or arbitrary workloads as outside the initial trust model.
- Keep app runtime and management/monitoring resources separated. Set limits and capacity headroom. Separate preview secrets from production. Avoid unexpected deletion or privileged container access.
- Favor existing proven tools for standard functions. Add a separate broker, new microservices, custom pod scheduler, multi-cloud, AI integration, managed DBs or competing GitOps controller only when the agreed scope and evidence warrant it.
- Hibernation is opt-in for eligible apps; no automatic replay of unsafe requests, no waking explicit stops, bounded wake coordination. Initial HPA and hibernation policies are mutually exclusive.
- Track implementation status honestly. Include risks of single-node architecture, cold starts, external state changes and cloud pricing.

## Testing and delivery

Test meaningful behaviour at each increment. Include real integration tests, especially queue/concurrency, duplicate events, stale builds, crash after Kubernetes write, unhealthy rollout, rollback, preview close race, wake races and resource limits. Verify end-to-end behavior on a real local cluster where available; label mocks as such. Record actual measurements and methodology before modifying CV claims. Prior targets (70% manual efficiency, <30s recovery, 60% lower idle workload memory) are goals only.

Use local development first. Cloud templates and plans can be prepared without applying them. Before creating resources that consume credits or could incur charges, verify budget/account/region/access and obtain appropriate owner authorization if required. Never assume AWS services are free forever. Do not destroy infrastructure or overwrite user data outside authorised scope.

Keep setup commands, migrations, test instructions, architecture, ADRs and runbooks current. If a proposed tool or design is infeasible, explain why and propose a simpler equivalent consistent with the project's goals. Avoid treating examples or provisional values as mandatory requirements.
