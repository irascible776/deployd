# ADR 001 — K3s from Day One and Modular Monolith with Separate Workers

- **Status:** Accepted (19 December 2026)
- **Deciders:** Utkarsh (owner)

## Context
GhostShip needs to run real container orchestration locally on a laptop (4 CPU, 7.7 GiB RAM, 25 GiB free disk) and later on a single AWS EC2 host, while exposing strong SDE and DevOps concepts without solo-developer over-engineering.

## Decision
1. **Runtime:** Use **Kubernetes via K3s** from day one (**k3d** locally for development, native K3s on EC2 in M7). Build OCI images with Docker; K3s runs them via `containerd`.
2. **Codebase shape:** Use a **modular FastAPI monolith** plus **independently running Python worker processes** (`python -m app.worker`) from the same codebase.
3. **Only split out a separate service** when its runtime/traffic profile genuinely differs (for example, the always-on `wake_gateway/` data-plane proxy in M9).

## Alternatives Considered
- **Docker-only engine first, rewrite for K8s later:** Rejected — wastes effort building two orchestration engines.
- **Microservices from day one:** Rejected — adds internal RPC contracts, duplicate schemas, and debugging overhead without giving any scaling benefit that separate worker processes don't already give.

## Consequences
- Workers can still be deployed on separate instances by pointing them at the same `DATABASE_URL` and Kubernetes API.
- Single-node K3s is a single failure domain; Pod restarts and rolling updates work, but node loss requires restore or future multi-node HA.
- Must budget RAM tightly on a 7.7 GiB laptop (especially when adding Prometheus/Grafana in M6).


## Local installation update

Run the Next.js standalone server, FastAPI API, worker and wake gateway as separate workloads on the same cluster. The local PostgreSQL StatefulSet has its own Helm release so it is ready before the platform migration hook runs. Keep the installation keys outside the cluster and back them up separately. The lifecycle scripts use a dedicated k3d context and an installation marker. A stopped cluster retains data. A reset destroys the local volume. The previous Docker database remains separate until an explicit migration. See [the recovery tests](../phase1_live_test_report.md).
