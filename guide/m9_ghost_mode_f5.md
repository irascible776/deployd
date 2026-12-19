# M9 — Ghost Mode: Hibernation & Single-Flight Wake-Up (F5)

## Goal
Build GhostShip's signature differentiator: **opt-in idle hibernation (scale-to-zero)** plus an always-running **wake gateway** with **PostgreSQL-backed single-flight coordination** so 100 concurrent requests to a sleeping app trigger exactly **one** logical wake job.

> **Important honesty note:** Scaling idle Pods to zero frees **host RAM/CPU** for other apps — it does **not** automatically lower a fixed EC2 instance's bill while the VM keeps running.

## Concepts You'll Learn
- Single-flight / request coalescing across processes (via DB state + unique active wake constraint)
- Sleep/wake state-machine races (request arrives right as idle watcher scales to zero!)
- Safe HTTP semantics (`GET`/`HEAD` wake page + `503 Retry-After`; **never** silently replay unsafe `POST`/`PUT`/`DELETE`!)
- Bounded memory & backpressure (don't buffer 100 pending request bodies while waking!)
- Workload eligibility & mutual exclusivity with HPA (`F6`)

## Suggested Modules
```text
backend/app/hibernation/
  idle_watcher.py               # Checks fresh metrics + gateway activity, queues sleep job
  wake_coordinator.py           # Atomic Sleeping → Waking + single unique wake job
wake_gateway/                   # Small standalone always-on HTTP proxy (separate data-plane process!)
  main.py                       # Route by hostname, track active reqs/last_activity, proxy or wake
  readme_wake_gateway.md
```

## Step-by-Step Checklist

### 1. Eligibility & mutual exclusivity guard
- Ghost Mode is **opt-in** per environment (`hibernate_enabled = true`).
- Reject enabling both **Ghost Mode** and **HPA** on the same environment!
- Exclude continuous workers, cron jobs, stateful apps, and persistent WebSocket/SSE apps initially.
- Never hibernate an app that is rolling out, explicitly `stopped`, `deleted`, or has **stale/unavailable metrics**.

### 2. Build the always-on `wake_gateway/`
- For opt-in hibernating apps, Traefik routes their hostname through `wake_gateway/` **even while awake** (no fragile Ingress flipping at sleep time!). Non-hibernating apps can bypass it.
- Track in-flight request count and `last_activity_at` per environment.
- When **Ready**: forward request to the app's K8s `Service` with bounded timeout & size limits.
- When **Stopped / Deleted**: return clear stopped/404 response — **never** auto-wake!
- When **Sleeping / Waking**:
  - Call internal wake endpoint (`POST /internal/environments/{id}/wake` with internal auth token).
  - For browser `GET` requests: return a clean lightweight **Waking up...** HTML page that polls status and redirects when Ready.
  - For API / non-browser clients: return `503 Service Unavailable` with `Retry-After` header.
  - Do **not** silently buffer or auto-replay non-idempotent requests (`POST`, `PATCH`, `DELETE`, etc.).

### 3. Implement single-flight `wake_coordinator.py`
Use a PostgreSQL transaction + unique active wake constraint (`UNIQUE(env_id, wake_epoch)` or conditional state update):
```text
UPDATE environments
SET observed_status = 'waking', wake_epoch = wake_epoch + 1
WHERE id = :env_id AND observed_status = 'sleeping'
RETURNING wake_epoch;
```
- Only the **first** caller transitions `sleeping → waking` and inserts **one** wake job.
- The other 99 concurrent callers see `waking` and attach/return the existing wake state — zero duplicate scale jobs!
- Worker acquires `environment_lock`, scales Deployment back to baseline (`1`), verifies `/readyz`, updates status to `running`, and records `ghostship_wake_duration_seconds`.

### 4. Handle the Sleep ↔ Wake race
Inside `idle_watcher.py` and the sleep worker job:
- Recheck `last_activity_at` + `in_flight_requests == 0` + `desired_generation` *after* acquiring `environment_lock`.
- If a new request arrived just as sleep started → abort sleep or immediately transition to wake without losing the request's intent!
- Hibernation remembers `active_revision_id` — sleeping is a resource state, **not** a new release.

## Debugging Tips
- **App wakes then immediately sleeps again:** reset `last_activity_at = now()` when a wake finishes so the full idle threshold starts cleanly from wake completion!
- **Gateway memory spikes under 100-request burst:** make sure requests return the wake page / `503` promptly instead of holding open request bodies.

## Acceptance Gate
- [ ] Idle opt-in app scales to zero after configured threshold (`60s` in demo); zero app Pods remain.
- [ ] 100 concurrent requests to a sleeping app create **exactly 1** logical wake job and restore service cleanly.
- [ ] Request arriving mid-sleep resolves safely to `running`/`waking` (never stuck `sleeping`).
- [ ] Manually stopped/deleted apps do **not** wake on incoming traffic.
- [ ] Stale metrics or active in-flight requests prevent hibernation.
- [ ] Unsafe HTTP methods (`POST`) are not silently replayed.
- [ ] Cold-start latency and app-only RAM reclaimed are recorded honestly (separate from wake-gateway overhead).

