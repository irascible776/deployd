# helm

Packages the GhostShip control plane (`api`, `worker`, optional `wake_gateway`, RBAC, Services, and Ingress) as a versioned Helm chart (M7). Hosted user apps are still created dynamically by GhostShip workers via the Kubernetes API.

- **Start reading:** [ghostship/Chart.yaml](ghostship/Chart.yaml) and [ghostship/values.yaml](ghostship/values.yaml).
- **Depends on:** `helm` v3+/v4+ and Kubernetes (K3s/`k3d`).

