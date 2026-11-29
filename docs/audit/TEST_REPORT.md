# Test Report

Environment: Linux, PostgreSQL 16, Python 3.14.10 locally (CI targets 3.12), Node 22.23.1, Next.js 16.4.6, Flutter stable toolchain.

## Executed results

| Component | Command / scenario | Result |
|---|---|---|
| Backend | `.venv/bin/python -m pytest tests --ignore=tests/live_auth -q` | Baseline 162 passed |
| Backend final | full suite after all changes | 165 passed; the preceding 164-test coverage run measured 77% line coverage |
| Database | concurrency and database integration suites | Passed within the final 165 tests |
| Migration | create fresh schema; run `migrate_startup_schema.py` twice | Passed twice after fixes |
| Flutter | `flutter analyze` | No issues |
| Flutter | `flutter test` and `flutter test --coverage` | 36 passed; 19.8% line coverage (1,020/5,146) |
| Flutter | `flutter build apk --debug` with test defines | Passed; `app-debug.apk` created |
| Admin | `npm run lint` | Passed |
| Admin | `npx tsc --noEmit` | Passed |
| Admin | `npm run build` | Passed; 34 routes/pages generated |
| Admin | `npm audit --audit-level=high` | Passed; 0 vulnerabilities |
| Admin E2E | Chromium authenticated/unauthenticated smoke | 8 passed |
| Cross-browser baseline | unauthenticated protection on Chromium, Firefox, WebKit, mobile Chrome | 7 passed; 1 WebKit launch blocked by missing `libicu74`/`libjpeg-turbo8` |

## Skipped or blocked

- `tests/live_auth`: requires real Asgardeo admin/member credentials and tenant network access.
- Authenticated real-admin Playwright suites: require a real saved admin state and live backend/IdP; synthetic smoke coverage was used and is not claimed as live Asgardeo E2E.
- Flutter `integration_test` device suite: no `integration_test/` device harness and no attached emulator/device.
- iOS build: unavailable on Linux and signing credentials were not provided.
- Full load test: existing safe local performance tests passed; no production load was attempted.

## Coverage gaps

Backend coverage is strongest in circulation (90%), reservation/ownership/security, and model/schema code. The largest gaps are sheet-sync service/scheduler (30–34%), content routes (31%), and external auth failure branches. Flutter coverage is low because repository/network and many screen states lack unit/widget instrumentation. These gaps prevent claiming the requested 90% target.
