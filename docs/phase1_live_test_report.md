# Phase 1 live test report

Date: 25 December 2026. Scope: containerized platform installation and recovery. The fresh `deployd-local` cluster uses HTTP port 8081. The isolated restore cluster used port 8082. Networking results are in the [Phase 2 report](phase2_live_test_report.md).

## Result

Phase 1 installation, browser access, database persistence, backup restoration, and repeated startup passed after two implementation fixes. The final `deployd-local` installation has 1/1 Ready dashboard, API, worker, wake gateway and PostgreSQL workloads, with Grafana, Prometheus and kube-state-metrics Ready. Its API `/readyz` and dashboard `/healthz` returned HTTP 200. The launcher exited, leaving all services available inside Kubernetes.

The local machine ran out of usable Kubernetes disk headroom while three k3d clusters and duplicated images were present. The full-cluster restart initially caused pod eviction and image garbage collection. After removing the disposable restore cluster, unused host image copies and npm cache, disk pressure cleared and the launcher rebuilt/imported images successfully. This is an environmental capacity limit and a concrete risk for small single-node installs. There is no automatic disk capacity check yet. The old Xindia cluster also lost its imported images. The follow-up below records its recovery.

## Acceptance checks

| Check | Observation | Result |
| --- | --- | --- |
| Fresh single-command install | `./scripts/start_local.sh` created `k3d-deployd-local`, PostgreSQL PVC, migration Job, Helm platform, observability and ingress | Pass |
| Platform independent of terminal | Script exited and the dashboard continued to serve HTTP 200 from its Kubernetes Deployment | Pass |
| Helm and shell syntax | Both Helm charts linted; Bash syntax checks passed | Pass |
| Repeated startup | First repeat failed in migration hook due injected `WAKE_GATEWAY_PORT`; fix added `enableServiceLinks: false`; next repeat completed successfully without duplicate projects | Pass after fix |
| Dashboard and API pod replacement | Deleted pods and observed their Deployments return to Ready | Pass |
| PostgreSQL pod replacement | Deleted StatefulSet pod; PVC stayed bound and the fixture project and secret counts remained one each | Pass |
| Full cluster stop/start | Restart initially encountered disk pressure; after local cleanup, script reimported garbage-collected images, migrations completed and platform returned to Ready | Pass after host cleanup; capacity risk remains |
| Backup | `backup_platform.sh` produced a nonempty PostgreSQL custom dump; matching encryption key remained private | Pass |
| Fresh restore | Fresh `deployd-restore` cluster loaded dump; migration hook validated decryption; project and variable counts were one each | Pass after recovering an interrupted cluster bootstrap |
| Restored browser login | Chrome signed in to the restored dashboard and displayed `phase1-fixture` | Pass |
| Ownership guard | `GHOSTSHIP_CLUSTER_NAME=ghostship` was rejected by the lifecycle script | Pass |
| Invalid configuration | Missing Docker, invalid port and conflicting encryption key were rejected before installation | Pass for these cases |
| Disposable reset | Rejected mismatched confirmation, then removed the dedicated disposable cluster with matching confirmation | Pass with manually supplied node marker |

## Actual Chrome browser results

Chrome was driven by Playwright against the live dashboard, not a mocked page. Invalid login displayed a clear error. Login with the generated local operator credential opened the dashboard. At 360px width the dashboard had no horizontal overflow and no JavaScript page errors. The browser created `phase1-fixture` through the modal, opened its detail page, uploaded a one-key dummy `.env`, confirmed the import and saw a masked value. After the full cluster restart, Chrome loaded the same project and masked secret at 390px with no page errors or horizontal overflow. On the separate restored cluster, a fresh Chrome session logged in and found the project.

Evidence: [desktop dashboard](phase1_evidence/phase1-desktop.png), [mobile dashboard](phase1_evidence/phase1-mobile.png), [masked import](phase1_evidence/phase1-import.png), [after cluster restart](phase1_evidence/phase1-after-restart.png), [restored dashboard](phase1_evidence/phase1-restored.png). The database check confirmed the stored secret used the expected encrypted format. No secret value is shown in these images or this report.

## Issues found and changes made

1. Helm rejected a Markdown README under the database chart's templates directory. `.helmignore` now excludes that README. Both charts lint successfully.
2. The migration Job picked up Kubernetes Service link variables, including a nonnumeric `WAKE_GATEWAY_PORT`. That prevented repeated startup. The Job now sets `enableServiceLinks: false`.
3. An interrupted restore cluster creation left its Docker node present before the launcher wrote its ownership marker. The launcher now writes an installation marker and can resume its own interrupted creation. It continues to reject unrelated cluster names.
4. Running three local k3d clusters, duplicated images and builds on a filesystem with little free space triggered `DiskPressure`, eviction and image garbage collection. The disposable restore cluster was deleted after verification. Unused host Docker image copies, npm cache and generated frontend `.next` output were cleared. The primary Phase 1 installation then recovered. Add an explicit local disk capacity check and guidance before repeating this on a constrained host.

## Remaining limits

- The browser fixture was a project record with a dummy secret. This phase did not deploy an application image, exercise GitHub CI, prove cross-app networking or test rollback. Those belong to later phases.
- The backup contains platform PostgreSQL data. It does not contain hosted application data, a registry, or an off-machine backup. The matching encryption key must be preserved separately. Restore was tested from a quiescent fixture, not from a busy deployment queue.
- The local persistent volume survives pod and cluster restart. Deleting the k3d cluster destroys its volume. A true machine-loss restore requires an off-machine copy of the dump and key.

## Follow-up acceptance, 26 December

The disposable reset rejected a mismatched confirmation. After an early attempt overlapped cluster creation and a second timed out, a clean k3d creation of deployd-resetready completed. The test supplied the local node ID marker, invoked reset with its exact confirmation and verified the cluster and image volume were gone. Both real cluster records survived. The launcher now requires a matching runtime label to recover an interrupted creation. That new recovery guard has only been syntax checked.

Rebuilt the original trusted Xindia contexts and reimported both images. Restored the original API, worker and gateway through Helm, submitted fresh immutable releases and restored the previous temporary web permission. Both app pods reached 1/1 and web bootstrap returned 200. The reset and missing-image items above are closed. Disk capacity remains limited.
