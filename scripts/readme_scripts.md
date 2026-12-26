# Local lifecycle

Start with [start_local.sh](start_local.sh). Use Bash, Docker Engine, k3d, recent kubectl (including wait --for=create), Helm, Python 3 standard library and curl with --retry-all-errors. Allow internet access for uncached builds and pulls. The launcher reports missing prerequisites. It does not install host packages.

Run ./scripts/start_local.sh or the install_local.sh alias. This builds three images and installs PostgreSQL, migrations, platform and monitoring. No host Node.js or backend virtualenv is needed. The launcher uses a temporary kubeconfig and records the Docker node ID. Cluster selection is restricted to dedicated deployd-* names.

Default cluster deployd-local binds loopback HTTP 8081 and HTTPS 8444. Open http://deployd.localtest.me:8081 after startup. TLS provisioning is deferred. Set GHOSTSHIP_CLUSTER_NAME, GHOSTSHIP_HTTP_PORT and GHOSTSHIP_HTTPS_PORT together for a different installation. Keep the same settings for all lifecycle commands. Port mappings are fixed at creation.

On first start optionally export OPERATOR_EMAIL and OPERATOR_PASSWORD. Otherwise the username is user and the password is generated. Read the operator fields privately in .local/<cluster>/platform_keys.json. Never share this file. It contains the database password and encryption key. Host backend/.env is not loaded. The launcher never imports application secrets from a developer checkout.

- status_local.sh lists resources and checks HTTP endpoints.
- stop_local.sh preserves volumes. Run start_local.sh to resume.
- backup_platform.sh creates a private PostgreSQL custom dump under .local/backups. Preserve the corresponding platform_keys.json separately. These local dumps are unencrypted and exclude application data, images and external services.
- reset_local.sh requires a matching --delete-<cluster> argument. It destroys the dedicated cluster and local volumes and archives local key material. Only use on disposable installations.

## Isolated migration rehearsal

Keep the old ghostship cluster, Docker database and .local/platform_keys.json intact. Use ./scripts/backup_platform.sh --legacy for the original running ghostship-postgres container. Use trusted dumps only. Pick unused ports and a fresh name.

```bash
export GHOSTSHIP_CLUSTER_NAME=deployd-restore
export GHOSTSHIP_HTTP_PORT=8082
export GHOSTSHIP_HTTPS_PORT=8445
./scripts/restore_platform.sh /path/to/platform.dump /path/to/platform_keys.json
```

Restore stages the dump before the first start, rotates DB and session credentials, restores in one transaction, then runs migrations and validates encrypted environment variables. Existing operator password hashes are retained. For a legacy account with a custom username supply the original OPERATOR_EMAIL. A failed restore blocks platform installation. Resolve the error before rerunning start_local.sh. Restored workers may process queued jobs and reconcile projects. Use a quiescent snapshot with isolated dependencies and no live pending operations. Verify history, account, secret decryption and workloads before any cutover.

## Phase 1 handoff

No tests yet. Follow the [completion plan](../deployd_completion_plan.md) in order after the model switch. Run shell checks, Helm lint/render with dashboard and migrations enabled, image builds and real k3d installation. Verify migrations, idempotency, terminal independence, recovery and restore. Use Chrome for login, dashboard API requests, fixture creation, dummy .env import, refresh and post-restart checks. Save sanitized evidence. Stop before Phase 2 if any acceptance gate fails.

Existing run_live_full_stack_e2e.py and run_live_devops_benchmarks.py drivers target the legacy development setup. Review their database and cluster targets before use.

### Interrupted Helm operation

If Helm reports an operation in progress, check the release history in the dedicated cluster and verify that no installer is still running. A pending release can outlive its launcher. Review the last successful revision and database migration compatibility before rolling back. Preserve the database and keys. A cluster reset is destructive and is unnecessary for a stale Helm operation.

Use `./scripts/import_local_images.sh localhost/server:v1 localhost/web:v1` to import trusted local tags into the managed cluster. Submit each printed manifest digest to the matching project.

## Encrypted backup and recovery

Run from the repository root with Docker, GnuPG and the local cluster tools installed. Select a running managed cluster. The backup script streams a PostgreSQL custom archive to GnuPG, checks the encrypted result with pg_restore and rotates matching archives. The daily user timer runs at 03:15 local time and catches up when the user manager starts. The cluster must be running. Inspect failures with journalctl.

```bash
export GHOSTSHIP_CLUSTER_NAME=deployd-demo
./scripts/backup_platform.sh
./scripts/schedule_backup.sh
systemctl --user status deployd-demo-backup.timer
journalctl --user -u deployd-demo-backup.service
```

Keep the database encryption key in the original platform_keys.json and the backup passphrase in .local/backup_keys/deployd-demo.key separately from .local/backups. Both are required. A second device or secure vault is needed for host-loss protection. To use a mounted backup target, set DEPLOYD_BACKUP_DIR to the mount point in the service environment. A missing mount aborts the backup.

For a full restore, choose an unused target name and ports. Use a trusted encrypted archive. Allow space for a temporary plaintext dump, which is removed after successful import. Resolve any failed import before restarting.

```bash
export GHOSTSHIP_CLUSTER_NAME=deployd-restored
export GHOSTSHIP_HTTP_PORT=8083 GHOSTSHIP_HTTPS_PORT=8446
./scripts/restore_platform.sh /path/to/archive.dump.gpg \
  .local/deployd-demo/platform_keys.json .local/backup_keys/deployd-demo.key
```

Reimport local images or configure registry access. Verify the operator, release history and decrypted variables, then restart the verified revision. Check the public response and workload network policy. See [the rehearsal](../docs/phase10_evidence/readme_phase10_evidence.md).
