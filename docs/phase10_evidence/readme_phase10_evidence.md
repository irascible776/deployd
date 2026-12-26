# Phase 10 · Security and recovery rehearsal

The source was deployd-demo on local k3d. The daily systemd user timer runs at 03:15 with 14-day local retention. The immediate service run produced a second encrypted backup. Off-machine storage is deferred. Both key files are separate from the archives on the same computer. [Timer](timer.txt)

- [Chrome dashboard](browser.json) verified login, protected endpoints, logout and denial after logout. The existing local dashboard uses HTTP.
- [Chrome HTTPS](https.txt) verified Secure, HttpOnly and SameSite=Lax against the restored API on a temporary local TLS endpoint with a self-signed certificate. The API test also rejected a foreign-origin write.
- The first fresh PostgreSQL restore took nine seconds. Disk pressure prevented scheduling on deployd-local and the worker reported rollback_failed. The failed drill namespace was removed. [First attempt](restore.txt)
- A second fresh database restored the encrypted archive and retained the account, encrypted canary, active digest and failed release history. The isolated worker ran against a fresh namespace and hostname on deployd-demo. The v2 image was already available. Database import through successful HTTP response took 16 seconds. This excludes cluster creation and image download. [Drill](drill.txt)
- The restored pod had CPU and memory bounds, non-root execution, privilege escalation disabled, no host mounts, no automatic API token and an owned NetworkPolicy. Chrome saw v2 on both sites. [HTTP checks](live.txt)
- A wrong backup key failed before cluster creation. Helm lint, TLS rendering and monitoring dry run passed. The focused backend run passed 27 tests.

This rehearsal used a temporary PostgreSQL container and API process. A full fresh-cluster restore via restore_platform.sh remains outstanding. The Helm and monitoring changes require deployment. Existing installations must retire the old Prometheus ingress and rotate the Grafana admin account. The new local Grafana password file is .local/[cluster]/grafana_password. Public TLS and off-machine recovery remain unverified.
