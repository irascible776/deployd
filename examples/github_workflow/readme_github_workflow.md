# Trusted GitHub CI

Copy ghostship.yml and notify.yml into .github/workflows on the default branch. Add the application test command to .github/scripts/test.sh and set the push branch in ghostship.yml. Match the repository ID, owner/name, branch and lowercase GHCR image prefix in deployd. Set DEPLOYD_BUILD_CONTEXT and DEPLOYD_DOCKERFILE relative to the checkout root, plus DEPLOYD_PUBLIC_BUILD_ARGS if needed.

Configure the GitHub webhook for push and optionally pull_request at the externally reachable HTTPS API path /integrations/github/webhook. Its secret must match GITHUB_WEBHOOK_SECRET. Set Actions secrets GHOSTSHIP_URL to the API origin and GHOSTSHIP_CALLBACK_TOKEN to the same value as GITHUB_CALLBACK_SECRET. Supply those server secrets and GITHUB_API_TOKEN to the launcher on each startup. A loopback hostname is inaccessible to GitHub hosted runners.

The first workflow tests, pushes and uploads an immutable image reference. The second downloads the matching attempt after completion, reads JSON without executing repository code and sends the callback. Inspect the build and release history after a push.
