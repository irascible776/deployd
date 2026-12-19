# ADR 005 — Mutually Exclusive Ghost Mode (F5) and CPU HPA (F6)

- **Status:** Accepted (19 December 2026)
- **Deciders:** Utkarsh (owner)

## Context
Ghost Mode (F5) scales idle stateless HTTP apps down to `0` replicas and wakes them back to baseline via a single-flight Postgres wake job. Kubernetes Horizontal Pod Autoscaler (F6) adjusts `replicas` between `min` and `max` based on CPU usage. Letting both controllers touch `spec.replicas` at the same time causes thrashing and conflicting state.

## Decision
1. Model `scaling_mode` on each environment as an explicit enum: `fixed` | `hibernate` | `hpa`.
2. **Enforce mutual exclusivity:** an environment cannot enable both Ghost Mode (`hibernate`) and CPU HPA (`hpa`) simultaneously.
3. When `scaling_mode == 'hpa'`, GhostShip's `manifest_builder` omits `spec.replicas` and `drift_detector` ignores `replicas` so GhostShip's reconciler never fights HPA.
4. Explicitly stopping an HPA-enabled environment removes/disables the HPA first before scaling to `0`.

## Alternatives Considered
- **Combined scale-from-zero + CPU autoscaler (e.g., KEDA):** Powerful, but adds extra CRDs/controller complexity and hides our own single-flight wake orchestration. Possible future extension.

## Consequences
- Zero controller fighting over replica count.
- Clean separation of interview stories: M9 proves single-flight hibernation & wake-up; M10 proves CPU autoscaling without reconciler conflicts.

