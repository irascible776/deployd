# scripts

Holds reproducible local automation and benchmark drivers that run real `k6` load tests against `k3d-ghostship`, live `wake_gateway`, and PostgreSQL, saving raw JSON outputs into `docs/benchmarks/`.

- **Start reading:** [start_local.sh](start_local.sh) for one-command local startup, then [run_live_devops_benchmarks.py](run_live_devops_benchmarks.py).
- **Depends on:** `k6`, `kubectl`, running `ghostship-postgres` (`127.0.0.1:5433`), running `k3d-ghostship`, and `backend/.venv`.

