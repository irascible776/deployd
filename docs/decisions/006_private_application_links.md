# 006 · Private application links

Accepted for trusted, single-operator workloads. Keep the dashboard and API on one origin. Traefik routes /api/v1 to FastAPI and the remaining dashboard paths to Next.js.

Store incoming production environment IDs on the destination. Reject self-links, duplicates, previews and foreign or tombstoned callers. Resolve current owned namespaces when building the policy. Allow the named TCP port http from those namespaces. Every pod in a granted namespace shares that access. Keep the existing platform, kube-system and same-namespace rules. This controls inbound connections to pods. Public ingress and application authentication remain separate concerns.

A worker reads the latest grants under the environment lease and applies the owned NetworkPolicy. Changing a grant does not roll the app or advance the release generation. Deploys and rollbacks use current permissions. The reconciler compares the policy with current settings. With automatic repair enabled, policy-only drift enters the same queue as a network job. A foreign policy is a conflict.

Use absolute internal DNS names and ndots=1 on application pods. This avoids resolving external dotted names through a host search suffix first. Short cross-namespace aliases can now resolve externally first, so use the generated address.
