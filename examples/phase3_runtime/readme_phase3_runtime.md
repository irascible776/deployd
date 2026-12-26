# Phase 3 runtime fixture

This folder contains a small Node HTTP app and a live test for public build arguments, runtime configuration, and secret version deletion. Start with `live_test.py`. It creates a disposable `phase3-runtime-*` project, builds two local images from `Dockerfile`, imports them into the dedicated k3d node, exercises the API, inspects Kubernetes with the typed Python client, then requests deletion of its project.

The fixture depends on Docker, a running local GhostShip installation, the backend Python virtual environment, and a kubeconfig for the dedicated test cluster. It uses only generated dummy secret values. Its HTTP response includes a secret digest for equality checks and never returns a raw secret.

From the repository root:

```sh
KUBECONFIG=/path/to/dedicated.kubeconfig \
GHOSTSHIP_KEYS_PATH=.local/deployd-local/platform_keys.json \
backend/.venv/bin/python examples/phase3_runtime/live_test.py
```

Set `GHOSTSHIP_API_URL`, `GHOSTSHIP_INGRESS_URL`, `GHOSTSHIP_KUBE_CONTEXT`, and `GHOSTSHIP_K3D_NODE` when using another dedicated local installation. The script reads operator credentials from the local keys file without printing them. Project deletion is asynchronous; verify its namespace disappears after the script exits.
