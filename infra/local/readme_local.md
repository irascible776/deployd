# local

Holds safe local `k3d` cluster scripts for developing and verifying GhostShip without cloud cost.

- **Start reading:** [start_local_cluster.sh](start_local_cluster.sh), then [verify_network_policy.sh](verify_network_policy.sh).
- **Depends on:** Real Docker Engine (not the PolyPulse PostgreSQL shell shim in `~/.local/bin/docker`), `k3d`, and `kubectl`.
- **Safety:** Scripts operate strictly on the `ghostship` cluster and throwaway `gs-netpol-test-*` namespaces.

