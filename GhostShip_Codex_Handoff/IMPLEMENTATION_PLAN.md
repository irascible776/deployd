# GhostShip | Build roadmap and acceptance gates

**Proposed development plan.** No implementation has begun in this handoff. Resume the technical discussion first. Begin coding when Utkarsh asks.

## 1. Development strategy

Work vertical slice first: build a demo container, deploy by image digest onto local Kubernetes, verify a URL, then automate. Use a local K3s-compatible runtime (k3d with Docker) before touching AWS. Use small demo fixtures, including healthy v1/v2, a deliberately failing readiness version, delayed startup, memory/CPU load and a simple HTTP response that identifies version. This keeps tests and explanations repeatable and independent of complex production portfolio apps.

Original roadmap was local Kubernetes/API/database → deploy images → routing → GitHub CI/CD → history/health/rollback → dashboard/logs → metrics → AWS/Terraform → PR previews → Ghost Mode → tests/documentation. The SDE follow-up added queue reliability, reconciliation, capacity and HPA. The gates below combine both.

## 2. Suggested repository layout

```text
ghostship/
  AGENTS.md
  README.md
  CONVERSATION.md
  PROJECT_SPEC.md
  ARCHITECTURE.md
  ENGINEERING_CONCEPTS.md
  IMPLEMENTATION_PLAN.md
  TESTING_BENCHMARKS.md
  backend/
    pyproject.toml
    app/
      api/
      auth/
      projects/
      integrations/github/
      deployments/
      orchestrator/
      routing/
      jobs/
      resources/
      reconciliation/
      monitoring/
      logs/
      hibernation/
      db/
      config.py
      main.py
      worker.py
    migrations/
    tests/
  frontend/
    app/
    components/
    lib/
    tests/
  infra/
    local/
    terraform/
    helm/ghostship/
    observability/
  examples/
    demo-http/
    broken-release/
    github-workflow/
  tests/
    e2e/
    failure/
    load/
  scripts/
  docs/
    decisions/
    runbooks/
    benchmarks/
  .github/workflows/
```

Adjust file structure to the actual codebase. Ensure setup instructions identify exact commands and pinned or locked versions. Never overwrite existing user code or instructions without inspecting them.

## 3. Milestones

| Milestone | Implementation | Acceptance gate |
|---|---|---|
| M0: design and environment | Decide initial workload contract, trust model, Git workflow, runtime and local resources; check Docker/k3d/kubectl, ports and prerequisites | Decision log and repeatable minimal cluster startup; no paid resources |
| M1: image to live app | FastAPI, PostgreSQL schema/migrations, minimal project/env API, worker job claim, K8s client, Deployment/Service/Ingress, demo image by digest | Register approved image, return 202, worker deploys, visit URL, inspect actual resources |
| M2: durable releases | Job states, locks, leases, events, idempotency, capacity checks, history, rollout readiness, automatic and manual rollback | Two concurrent apps, duplicate request dedupe, v1→v2, broken version recovery; persisted state |
| M3: Git and CI | Test/build/publish workflow, trusted webhook and build-result verification, commit ordering, immutable image mapping | Push trusted repository and obtain verified automatic deploy; late build cannot overwrite newer branch intent |
| M4: management UI + logs | Next.js forms/tables, project detail, deployment progress/history, metrics links, stop/restart/delete/rollback controls, SSE | Owner can operate without CLI for normal lifecycle; log stream resumes after reconnect |
| M5: reliability and reconciliation | Heartbeats, expiry, retry bounds, environment serialization, generation checks, deterministic apply, controller and drift detection | Kill worker after resource applied, retry/reconcile safely; simulate missing resource, closed intent, and manual drift |
| M6: observability | Prometheus, Grafana, platform counters/histograms, kube resource and Traefik metrics, basic runbook | Real CPU/memory, throughput, error/latency and job metrics visible; diagnose bad deploy using logs and dashboard |
| M7: reproducible cloud | Terraform VPC/EC2/IAM/SG/EBS, bootstrap, Helm, routing/TLS where domain available, cloud smoke test and cleanup | Reviewed plan; if account, permissions and budget permit, repeat demo on EC2 then verify teardown; otherwise record local tests and cloud prerequisites |
| M8: preview environments | PR head tracking, isolated namespaces/configuration, caps and cleanup | Two PR previews have distinct URLs; update one, close one while building, no resurrection or prod credential leak |
| M9: Ghost Mode | Opt-in idle watcher, wake gateway, single-flight job, correct lifecycle and 503/wake UI, no unsafe replay | App scales to zero; concurrent requests create one logical wake job; app recovers and metrics compare memory/latency |
| M10: autoscaling | CPU HPA with requests and metrics server, admission policy, HPA vs hibernation exclusivity | Load test triggers scale up/down in appropriate window; desired-state loop does not fight HPA |
| M11: final portfolio evidence | k6 tests, failure matrix, security checks, measured results, diagrams, demo video optional, accurate CV bullets | All claimed features have working evidence; record gaps, limits, measured conditions and reproducibility |

M0–M6 give a strong local core MVP. M7 gives cloud/IaC evidence relevant to the JD. M8–M10 are valuable differentiators and can be separately released. Stop adding features if foundational reliability is not verified. Test throughout, not only in M11.

## 4. Practical step-by-step for the first three releases

### Release A — Minimal app deployment

- Bootstrap local cluster and check the ingress controller. Build and import or publish a small demo image.
- Run PostgreSQL with persistent storage and apply migrations.
- Create project and environment. Store desired revision and deploy job atomically.
- Implement single worker claiming and applying resources; use unique labels and ownership.
- Wait for correct rollout readiness; create stable route; return real URL and state.
- Test invalid image, unsupported port, over-resource request, and first deploy failure.
- Implement stop/delete and verify cleanup of only managed resources.

### Release B — Reliable CI-driven deployment

- Introduce durable revision/deployment history, worker leases, event logging, per-env coordination and conditional updates.
- Create GitHub test/build/publish workflow with trusted event path and exact digest metadata.
- Persist signed webhook delivery IDs; verify logical build intent and stale generation protection.
- Roll out v2, inject bad readiness and verify fallback to v1/last good config.
- Kill worker mid-work, expire lease, reprocess; ensure duplicate jobs don't create duplicate live objects.
- Build dashboard and event viewer; actual log streaming and API auth.
- Add operational metrics and a basic reconciliation loop.

### Release C — Cloud and differentiating lifecycle

- Reproduce instance and platform with Terraform and documented bootstrap, subject to budget.
- PR preview lifecycle and resource quota.
- Optional hibernation and safe wake gateway. Test active-connection restrictions.
- CPU-based HPA separately. Observe resource and performance changes.
- Record local/cloud environment and test evidence; write CV and interview material from actual results.

## 5. Minimal DevOps workflow and local operational checklist

Use developer tooling only after discovering which commands and privileges are available. Exact commands may depend on pinned tool versions. Illustrative inspection commands include:

```bash
docker version
kubectl version --client
k3d version
kubectl get nodes
kubectl get pods -A
kubectl get deployment,service,ingress -n gs-demo
kubectl describe deployment -n gs-demo demo
kubectl logs -n gs-demo deployment/demo --tail=100
kubectl get events -n gs-demo --sort-by=.metadata.creationTimestamp
kubectl rollout status -n gs-demo deployment/demo --timeout=120s
```

Do not treat these example resource names as existing. Write documented bootstrap and teardown scripts with safe namespace names and validation. Configure CI to run lint/type checks, unit/integration tests and build images. Pin tested versions. Keep local example environment files free of credentials. On cloud, use plan/apply separation and cost control.

## 6. Documentation alongside code

Maintain:

- README quickstart, architecture overview, prerequisites, limitations and feature status.
- Architecture decision records (ADRs) for runtime, queue, auth/build provenance, revision model, wake routing, HPA interaction and cloud scope.
- Runbooks: unhealthy deployment, ImagePullBackOff, resource quota/OOM, DB outage, stuck lease, TLS/DNS, PR cleanup, failed wake, cloud restore/teardown.
- API examples and schema migrations.
- Benchmark commands, raw logs/data, analysis and exact commit.
- A concise SDE/DevOps concept → file/function → test mapping.

No fabricated metrics, screenshots or claims. If a feature is only an integration scaffold, describe it as such.
