# Phase 5 browser baseline

Live read-only pass against `http://deployd.localtest.me:8081` using headless Google Chrome 158.0.8127.107 and Playwright Core. Operator credentials came from the local ignored `platform_keys.json` and were not copied into this folder. The existing `phase1-fixture` environment supplied the detail page.

For each viewport width (360, 390, 768, 1366, 1920 pixels; height 900), the pass captured login, authenticated dashboard, and environment detail screenshots. It checked that each page had no horizontal document overflow, that Tab reached the `deployd` link on the detail page, that Sign out returned to login, and that there were no uncaught page errors. All checks passed. See [results.json](results.json) for machine-readable outcomes.

Screenshots: `login-<width>.png`, `dashboard-<width>.png`, and `detail-<width>.png`. The pass did not mutate projects, environments, or source files. It is a smoke baseline, not a full accessibility or visual regression audit.

## Changed frontend smoke

The Next.js development server at `http://127.0.0.1:3105` was checked at 390 and 1366 px against the live API rewrite. Both widths showed the Dashboard heading and New project button, the existing fixture's environment page, and Settings with Scaling & resources and Deployments. There were no horizontal document overflow or uncaught page errors. See `dev-results.json` and `dev-dashboard-*.png`, `dev-environment-*.png`, `dev-settings-*.png`. A separate Chrome visit to `http://gh-live-smoke.localtest.me:8081` returned HTTP 200 and displayed `deployd live v2`; see `live-v2.png`.

## Kubernetes revision 11

The k8s-* screenshots show the packaged dashboard, environment and settings against port 8081. The first 1920 px detail check timed out on the loading screen at six seconds. The retry with a longer timeout passed. See k8s-results.json and k8s-retry.json. The application log download, filter and stream are covered in [Phase 6](../phase6_monitoring.md).

Read [the final acceptance report](../phase5_live_test_report.md) alongside accept-results.json. That file preserves the initial development run, including failures retested on Kubernetes.
