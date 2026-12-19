# frontend

GhostShip's Next.js + TypeScript + Tailwind CSS management dashboard (M4). Lets the operator manage projects, environments, secrets, scaling modes (`fixed` | `hibernate` | `hpa`), deployments, rollbacks, drift summaries, real metrics, and live SSE events/Pod logs without `kubectl`.

- **Start reading:** [lib/ghostship_api.ts](lib/ghostship_api.ts), then [app/page.tsx](app/page.tsx) and [app/environments/[id]/page.tsx](app/environments/[id]/page.tsx).
- **Depends on:** FastAPI control plane (proxied via `/api/*` rewrite in `next.config.ts` so HTTP-only session cookies stay same-origin locally).

