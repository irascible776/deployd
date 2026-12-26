# Recovery and drift

An expired lease invalidates heartbeats and completion immediately. Workers reclaim durable jobs under a new epoch. Reconciliation records a stale observation while Kubernetes is unreachable. An active job retains responsibility for verification. Automatic repair uses the verified desired revision and honours the environment repair setting. One terminal repair suppresses repeated attempts for the same drift signature until the next generation.

During a platform rollout, API and dashboard pods drain for ten seconds while Kubernetes removes their endpoints. The replacement must sustain readiness for five seconds. PostgreSQL uses persistent storage and the worker retries connection failures.
