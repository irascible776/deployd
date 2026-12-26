# ADR 004 — Operator Auth and Encrypted Secret Storage (D20)

- **Status:** Accepted (19 December 2026)
- **Deciders:** Utkarsh (owner)

## Context
GhostShip starts as a personal, single-operator platform for trusted repositories, but must still prevent unauthorized control-plane mutations, keep room for multi-account demos, and never expose plaintext secrets in Git, logs, API responses, or PR previews.

## Decision
1. **Authentication:** Single-operator login initially using a **hashed password** (Argon2/bcrypt) and a **signed HTTP-only session cookie** (`SameSite=Lax`, `Secure` on HTTPS). Keep `users` and `owner_id` ownership checks in the schema and every `/api/v1/*` route from day one.
2. **Secret storage:** Encrypt secret values stored in PostgreSQL using a **master key from environment config** (`SECRETS_MASTER_KEY`, Fernet/AES-GCM). Redact secret values in all API reads, `deployment_events`, and logs.
3. **Runtime delivery:** Materialize secrets into versioned Kubernetes `Secret` objects inside the target environment's namespace. Never copy production secrets into PR previews.

## Alternatives Considered
- **No auth for local MVP:** Rejected — easy to accidentally expose or miss ownership bugs before M4.
- **Kubernetes-Secret-only references without DB storage:** Simpler but makes UI-driven release snapshots/rollbacks harder to reproduce cleanly.
- **HashiCorp Vault / KMS:** Overkill for a solo single-node MVP; revisit for production multi-tenant hosting.

## Consequences
- Base64-encoded Kubernetes `Secret` objects are *not* encrypted at rest unless cluster etcd encryption is configured; document this limitation clearly.
- Rotating `SECRETS_MASTER_KEY` requires a dedicated re-encryption script (note in runbooks later).


## Versioned configuration and removal

File, paste and drop share the production-only dotenv endpoint. The review token binds the exact bytes, destination, merge or replace mode, and current key versions. Confirmation locks the environment and rejects stale reviews. Empty values are valid. Replacement removes every omitted runtime key, including plain configuration, but never changes project build arguments.

Each change appends a version. Deleting appends a marker with no value. A release stores the plain configuration and secret version numbers, and the worker reads encrypted values by environment, key and version. Consequently an older revision can restore an earlier credential. Deletion is not secure erasure. Revoke compromised credentials at the provider. Back up the encryption key separately from PostgreSQL.

Public build arguments are plaintext project metadata. The sample GitHub workflow consumes the repository variable DEPLOYD_PUBLIC_BUILD_ARGS. The operator copies the reviewed arguments into that variable. The control plane has no permission to modify the GitHub repository. Build arguments never come from encrypted runtime values.
