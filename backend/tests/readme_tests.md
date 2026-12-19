# tests

Will hold Pytest unit tests (pure logic and clearly labeled mocks) and integration tests against real PostgreSQL and local `k3d`.

- **Start reading:** Unit tests covering pure modules first (e.g., `manifest_builder`, `state_machine`, `drift_detector`) once added in M1–M5.
- **Depends on:** `backend/app/`, plus local PostgreSQL and `k3d` for integration tests.

