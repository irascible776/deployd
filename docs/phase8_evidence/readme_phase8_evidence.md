# Phase 8 verification

Local k3d cluster deployd-local, with PostgreSQL for the queue and real Kubernetes workloads. The isolated worker crash tests used database ghostship_queue8 and two per-run applications. The initial crash run hit ImagePullBackOff after the local probe image disappeared from the node cache. Importing the fixture digest and repeating both cases succeeded.

| Exercise | Evidence |
| --- | --- |
| API rolling update | [137 successful authenticated GETs and five fresh logins](upgrade.txt) |
| Pod deletion, image change and Service deletion | [Ownership checks, recovery and restored settings](drift.txt) |
| Worker killed before and after Kubernetes apply | [Two replacement workers and verified HTTP bodies](crash_recovery.txt) |
| Kubernetes access interrupted for the isolated client | [Stale observation and reconnect](kubernetes_outage.txt) |
| PostgreSQL StatefulSet restarted with persistent storage | [Historical deployment and revision IDs after restart](db_recovery.txt) |
| Desired and observed state in Chrome | [Live browser screenshot](browser.png) |
| Focused unit suite | [13 passed](unit.txt) |

The PostgreSQL restart interrupted a repair and one authenticated read returned HTTP 500. A retry succeeded. The worker recorded the failed verification. The restored digest and unrelated annotation were checked on the live Deployment. A later Service repair restored public routing. With automatic repair disabled, the image change remained visible until repair was enabled. The test restored the original setting.
