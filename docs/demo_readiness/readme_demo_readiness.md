# Deployd release demo

This walkthrough uses three tiny local images to show the deployment pipeline from an immutable digest to a healthy Kubernetes URL and automatic rollback. It uses no external application accounts or secrets.

## Start a fresh platform

Run from the repository root. Choose a new cluster name and unused loopback ports when keeping an existing installation.

```bash
export GHOSTSHIP_CLUSTER_NAME=deployd-demo
export GHOSTSHIP_HTTP_PORT=8082
export GHOSTSHIP_HTTPS_PORT=8445
./scripts/start_local.sh
```

The script creates k3d, installs the platform and monitoring, and prints the dashboard URL. Open [the dashboard](http://deployd.localtest.me:8082) and sign in with the operator credentials from `.local/deployd-demo/platform_keys.json`. Keep that file private.

## Run the release demo in the browser

Build and load the demo images into the same cluster. Copy the three printed digest references in order.

```bash
for mode in v1 v2 unready; do
  docker build --build-arg PROBE_MODE="$mode" \
    -t "localhost/deployd-demo:$mode" examples/release_probe
done
./scripts/import_local_images.sh \
  localhost/deployd-demo:v1 localhost/deployd-demo:v2 localhost/deployd-demo:unready
```

1. Click **New project**. Set the name to `release-demo`, allowed image source to `localhost/deployd-demo`, and port to `8080`. Keep the readiness path `/readyz` and health path `/healthz`.
2. Open the environment. In **Settings**, set the rollout timeout to **45 seconds** for the demo and save. Return to **Overview**. Paste the v1 digest into **Image digest** and click **Deploy**. Wait for **Running** and open the app URL to check that it displays `v1`.
3. Repeat with the v2 digest and verify the public page changes to `v2`.
4. Submit the unready digest the same way. It serves HTTP but returns 503 on `/readyz`. After the rollout deadline, open **Deployments** and expand **Failure details**. Look for **Rolled back** and confirm the current digest is v2. Reload the public page and check that it still displays `v2`.

The worker verifies the restored release before marking the rollback successful. The failed release remains visible in history. You can stop this demo cluster with `./scripts/stop_local.sh` while the demo environment variables are set.

## Startup verification on this host

The node now waits for the Kubernetes API and for node registration before readiness checks. The startup logs show a fresh cluster create and initial platform install. On this host, multiple k3d clusters exhausted filesystem watchers on the first attempt, and disk pressure evicted pods and local images on the next attempt. I paused the older `ghostship` cluster, adjusted the kubelet disk thresholds only in the disposable demo node, and reran the startup script. It completed including Grafana, Prometheus and kube-state-metrics. The existing `deployd-local` cluster remained running.

For a clean run, start with enough free host disk space to stay clear of Kubernetes image cleanup and eviction thresholds. If you hit `ImagePullBackOff` on one of these local digests, verify that the image remains in the demo node and repeat the import immediately before deploying.

[Initial startup log](startup_first_attempt.txt) · [Fresh install log](startup.txt) · [Successful retry log](startup_retry.txt)

## Chrome verification

On the fresh demo environment, Chrome submitted all three digests through the dashboard. v1 and v2 both became active. The third digest failed readiness while the public page still returned v2. After automatic rollback, Chrome showed **Rolled back** with the failure details expanded, and the exact v2 revision remained active. The public page returned HTTP 200 with body `v2` again. Chrome recorded no page errors.

[v1 deployment](v1_deployed.png) · [v2 deployment](v2_deployed.png) · [Rollback in the dashboard](automatic_rollback.png) · [Live app after rollback](site_after_rollback.png) · [Browser results and release IDs](browser.txt) · [Image digests](images.txt)
