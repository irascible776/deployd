# 007 · Bounded log delivery

Use Kubernetes timestamped log tails and a pod-specific SSE cursor. Each cursor identifies a timestamped line and its occurrence within the window. A full window can move even when its length stays constant. On reconnect, resume after the matching cursor. Signal a gap if it has expired. A pod replacement or burst can lose lines. Identical messages with an identical timestamp can be ambiguous at the window boundary.

The dashboard retains a bounded buffer. Application logs stay in Kubernetes, deployment events in PostgreSQL, and build logs in GitHub Actions. The Build view links to the original run so the dashboard never needs access to the repository token.
