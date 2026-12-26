# Release probe

Start with server.js. It serves HTTP on 8080, including /healthz and /readyz. Build and import from the repository root on the managed local cluster.

```sh
docker build -t localhost/phase7:probe examples/release_probe
./scripts/import_local_images.sh localhost/phase7:probe
```

Use the printed digest for every deployment. Set the application memory request to 64 MiB and limit to 96 MiB before running the memory case. Deploy PROBE_MODE=v1. Then start k6 and deploy v2, unready, crash, memory and slow in sequence. Wait for verification between releases. Finish by selecting the original verified v1 in deployment history.

```sh
TARGET=http://YOUR-APP.localtest.me:8081 k6 run --out json=samples.json --summary-export=summary.json examples/release_probe/load.js
```

The slow mode delays startup six seconds. Unready returns 503 only on /readyz. Crash exits immediately. Memory allocates 160 MiB. Only use a disposable environment with a memory limit.

To test failed recovery separately, deploy crash first and verify failed with no active revision. Next deploy expires with EXPIRES_MS set to an upcoming Unix timestamp in milliseconds. Let it become healthy, then deploy unready so that the retained revision expires before recovery. Verify rollback_failed, then deploy a fresh v1 without EXPIRES_MS. This exercise deliberately causes unavailability on the second URL.
