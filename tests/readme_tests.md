# tests

Holds cross-cutting end-to-end load and benchmark scripts (`load/` using `k6`). Unit, PostgreSQL, and `k3d` integration tests live in [../backend/tests/](../backend/tests/readme_tests.md).

- **Start reading:** [load/b02_rolling_update_and_rollback.js](load/b02_rolling_update_and_rollback.js), [load/b03_ghost_mode_100_burst.js](load/b03_ghost_mode_100_burst.js), and [load/b06_hpa_cpu_load.js](load/b06_hpa_cpu_load.js).
- **Depends on:** `k6` and a running local `k3d-ghostship` cluster.

