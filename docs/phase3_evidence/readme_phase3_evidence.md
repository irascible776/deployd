# Phase 3 browser evidence

The screenshots show an actual headless Google Chrome 158 session against the local dashboard at `deployd.localtest.me:8081` on 26 December 2026. The test signed in, created a disposable project, saved `NEXT_PUBLIC_LABEL=browser-test`, reviewed and confirmed an imported dummy `.env` secret, and checked that its value was absent from the visible review and saved pages. The 390px page had no horizontal overflow or JavaScript page errors. Both disposable test projects received HTTP 202 from project deletion after the run.

- `dashboard.png`: signed-in dashboard before the disposable project was created.
- `settings.png`: saved public build argument confirmation.
- `import-review.png`: server review of the dummy key without its value.
- `masked-secret.png`: imported key shown with a masked value.
- `mobile.png`: 390px environment view after import.

These images verify dashboard interactions only. Runtime application behavior, GitHub synchronization, and production secret isolation were not part of this browser run.
