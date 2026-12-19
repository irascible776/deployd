# M4 — Management Dashboard, Auth, Secrets & Live Logs (F7)

## Goal
Build a clean, functional Next.js dashboard so you can operate GhostShip without `kubectl` for day-to-day tasks, protect mutations with single-operator authentication, store secret values encrypted at rest, and stream real-time deployment events + bounded Pod logs over **SSE**.

## Concepts You'll Learn
- Cookie-based authentication, password hashing, and CSRF/CORS safety
- Encrypting secrets at rest (vs. K8s Secret base64 encoding!)
- **Server-Sent Events (SSE)** with `Last-Event-ID` resume cursor, heartbeats, and disconnect cleanup
- Bounded log streaming & backpressure from the Kubernetes API

## Suggested Modules
```text
backend/app/
  auth/
    auth_service.py             # Argon2/bcrypt password hash, signed HTTP-only session cookie
    secrets_cipher.py           # Fernet/AES-GCM encryption using MASTER_KEY from env
  logs/
    event_stream.py             # SSE over persisted deployment_events with Last-Event-ID
    pod_log_stream.py           # Bounded live K8s Pod log stream + clean cancellation
frontend/
  app/                          # Login, Projects list, Project detail, Deployments
  components/                   # Status badges, LogViewer, DeployHistoryTable, Forms
  lib/                          # Typed API client + SSE helper (camelCase functions)
```

## Step-by-Step Checklist

### 1. Operator Authentication (`auth_service.py`)
- Seed one owner account via CLI/env (never hardcode credentials in Git).
- Store Argon2/bcrypt password hash in `users`.
- Login endpoint sets an **HTTP-only, SameSite=Lax** signed session cookie (`Secure` in HTTPS cloud env).
- Every `/api/v1/*` route verifies session user AND checks `project.owner_id == user.id`.

### 2. Encrypted Environment Variables & Secrets (`secrets_cipher.py`)
- Add `environment_variables` table (`env_id`, `key`, `kind` config vs secret, `version`, `encrypted_value` for secrets).
- Never return secret plaintext in `GET` responses, `deployment_events`, or logs (mask as `••••`).
- When building a new Revision, materialize config into a `ConfigMap` and secrets into a versioned K8s `Secret` inside that environment's namespace.
- *(Remember: K8s Secret base64 is encoding, not encryption — note this limitation clearly in docs.)*

### 3. Deployment Event SSE (`event_stream.py`)
- Stream `deployment_events` ordered by `seq` / `id`.
- Honor browser's `Last-Event-ID` header so reconnects resume without missing or duplicating rows.
- Send periodic `: keep-alive` comment heartbeats so proxies don't drop idle streams.
- Persist events in Postgres so history survives Pod restarts.

### 4. Live Pod Logs SSE (`pod_log_stream.py`)
- Wrap Kubernetes API `read_namespaced_pod_log(..., follow=True, tail_lines=200)`.
- Let the user pick Pod/container and toggle `previous=True` (for CrashLoopBackOff debugging!).
- Enforce a bounded tail and max stream duration/buffer, and cancel the upstream K8s stream immediately when the browser disconnects.
- Clearly note in the UI: *"Pod logs are ephemeral until Loki is added; deployment events are durable."*

### 5. Next.js Dashboard Pages
Keep UI simple, fast, and honest (label unknown/unavailable metrics as `—`, never fake numbers!):
- **Login page**
- **Projects list:** status badge, active version/digest, URL link, last change
- **Project / Environment detail:**
  - Controls: **Deploy digest**, **Restart**, **Stop**, **Start**, **Rollback**, **Delete**
  - **Deployment history** table (commit, digest, status, duration, GitHub Actions run link)
  - **Live events & Pod log viewer** (SSE)
  - **Config & secrets** form (masked secrets)
  - **Resources** summary (CPU/RAM limits + links to Grafana added in `M6`)

## Debugging Tips
- **SSE stalls or buffers behind proxy:** return `Content-Type: text/event-stream`, `Cache-Control: no-cache`, and `X-Accel-Buffering: no`.
- **Leaked background log threads after browser closes tab:** test closing/reopening tabs repeatedly and confirm open connections return to baseline.
- **Lost cookies on localhost:** align frontend/API ports or use Next.js rewrites/proxy during local dev so cookies stay same-origin.

## Acceptance Gate
- [ ] Unauthenticated requests to `/api/v1/*` return `401`.
- [ ] Secrets are encrypted in Postgres and redacted in API responses, events, and logs.
- [ ] Full lifecycle (register, deploy, view history, restart, stop, rollback, delete) works from the UI without CLI.
- [ ] Refreshing/reconnecting browser resumes deployment events cleanly via `Last-Event-ID`.
- [ ] Closing a live Pod log tab cleanly cancels the backend K8s stream (no leaked tasks).

