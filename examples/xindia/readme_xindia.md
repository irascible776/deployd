# Xindia image preparation

Start with `server.Dockerfile`. Use BuildKit with the matching Dockerfile-specific ignore
file beside each Dockerfile. The contexts are `server/` and `web/X-India/Xindia/`
respectively. Both need their npm lockfiles. No image has been built or published yet.

- Server listens on 5000 unless PORT overrides it. Use /api/health for liveness and
  /api/health/detailed for readiness because the latter checks MongoDB.
- Choose a test-only .env under Env vars in the production environment of the local
  test project. Review every key before saving. MongoDB must be reachable from the pod.
- Web listens on 3000. Supply NEXT_PUBLIC_API_URL as a public build argument.
  Set SERVER_API_URL at runtime to a backend origin reachable from the web pod.
  A localtest.me address that resolves to loopback inside a pod points to that pod.
  Use the Traefik route with working cluster DNS for the backend hostname.
- Use image digests from trusted builds for both deployments. Local uploads are
  ephemeral. External storage is required for durable user files.
