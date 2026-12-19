# Runbook — ImagePullBackOff

## Symptom
Rollout times out with `ImagePullBackOff` or `ErrImagePull` in deployment events.

## Checks
```bash
kubectl describe pod -n <namespace> -l app=app
```
Verify the exact `image_ref` (`@sha256:...`) matches what exists in GHCR or was imported into `k3d`.

## Common Causes & Safe Fix
- **Local `k3d` test image missing from node:** run `k3d image import <image>:<tag> -c ghostship` and ensure `imagePullPolicy: IfNotPresent`.
- **Private GHCR package without pull secret:** either make the demo package public or attach a read-only `imagePullSecret` scoped strictly to that package.
- **Digest pruned from registry:** deploy a rebuilt image digest from CI.

## Verify Recovery
Pod transitions to `Running` / `Ready` and deployment finishes `active`.

