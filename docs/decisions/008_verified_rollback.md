# 008 · Verified rollback

Only a revision previously verified in the same environment is eligible for manual rollback. The API enforces this even for direct requests. A successful automatic rollback restores the active and desired revision together under the current fenced generation. The failed deployment and its original revision stay in history. A timeout is a failed verification even if Kubernetes subsequently recovers.

Pin probe budgets in new snapshots. Older snapshots use platform defaults. Keep scaling and caller permissions under current environment policy. History compares adjacent snapshots by field and variable name, without exposing values. A retained rollback target can still fail when its dependencies change.

Capacity estimates include HPA ceilings, updating workloads, surge and platform reserves. Namespace quotas and Kubernetes scheduling enforce actual usage while pods drain. Estimates are not atomic reservations across concurrent admissions.
