# Phase 3 · Configuration and secrets

The main installation uses deployd-local on port 8081. The separate Phase 2 Xindia installation on 8080 retains its previous dashboard and database. All writes in Phase 3 testing use disposable local projects and dummy values.

## API and persistence

Helm revision 8 on the main installation applied migration f311a64d52e0 and upgraded the API and worker. The migration adds project timeout and public build argument fields. A new variable kind records deletion without storing another value.

GPT-6 Sol tested the API against two scratch projects. Review and confirmation both returned HTTP 200. Replaying the old confirmation after a change returned 409. Reusing the same confirmation on a different environment also returned 409. The read endpoint masked secret values. The environment listed EMPTY and TOKEN as pending. The synthetic credential did not appear in reviewed responses. Both project deletions returned 202.

The focused command from backend was `.venv/bin/python -m pytest -q tests/test_unit_core.py tests/test_env_import.py`. All 23 tests passed with deprecation warnings. These include offline tests with mocked database sessions for the import protocol and revision isolation. The frontend passed `npm run typecheck -- --incremental false`.

## Operator decisions and limits

- Runtime imports default to merging. Replacement also removes omitted plain runtime configuration. Always review the removal list. Deletion stops a key from being part of a fresh release and retains historical encrypted versions for rollback.
- A project’s public arguments are intentionally readable. Use only NEXT_PUBLIC_ keys. The GitHub workflow template consumes the repository variable DEPLOYD_PUBLIC_BUILD_ARGS. Synchronizing the repository variable and workflow paths is manual. No GitHub build or push was performed in this phase.
- Phase 3 changes the primary installation only. The two local clusters do not share projects or credentials.
- The dashboard dependency installation reported one moderate and one high finding. Dependency upgrades were not applied during this phase.

## Release and browser evidence

Revision 9 deployed the dashboard. [Three real fixture releases](phase3_runtime_tests.md) showed the build label and runtime variables changing, including removal of the last secret. Both disposable API test environments reached deleted state. Their historical project records remain visible through the project list API.

In Chrome the project name opened the public app in a second tab. A new project has no working public URL yet. The source now links the name to its environment page. This navigation fix awaits the next dashboard build.

Chrome 158 on port 8081 signed in, created a project, saved a public argument, reviewed pasted dotenv data and confirmed a dummy secret. The value remained masked, with no page errors or horizontal overflow at 390 px. Both browser projects were submitted for deletion. See [screenshots](phase3_evidence/readme_phase3_evidence.md).

A second Chrome check reviewed and cancelled the original Xindia server file, rejected a duplicate on line 2, and reviewed an empty value in replacement mode before cancelling. No web dotenv file was present. Drag and drop, search, and bulk removal confirmation were not individually exercised in Chrome.
