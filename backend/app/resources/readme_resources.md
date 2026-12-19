# resources

Owns cluster capacity admission math (F2: requests, limits, rolling-surge headroom) and a clean placement strategy interface ready for future multi-server scheduling (Round Robin, Least Allocated, Best Fit).

- **Start reading:** [capacity_admission.py](capacity_admission.py), then [placement_strategy.py](placement_strategy.py).
- **Depends on:** `app/config.py` and `app/errors.py`.

