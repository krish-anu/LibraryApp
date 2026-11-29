# LibraryApp Project Audit

Audit date: 2026-11-27 (Asia/Colombo)  
Baseline: `main` at `51eb1f7`; worktree clean before the audit.

## Scope and method

The audit covered the tracked FastAPI, PostgreSQL, Flutter, Next.js, Asgardeo, Docker, CI, environment, documentation, and test code. Generated caches and local secret-bearing environment files were excluded from content review. Verification used a disposable PostgreSQL 16 database, Flutter/Android tooling, a production Next.js build, Chromium/Firefox/WebKit/mobile browser projects where host dependencies allowed, and the existing automated suites.

## Findings

| ID | Severity | Location | Root cause / reproduction | Resolution / verification |
|---|---|---|---|---|
| AUD-01 | P0 | `admin/package-lock.json` | `npm audit` on the baseline reported 18 advisories, including a critical Next.js issue. | Lockfile upgraded Next.js 16.2.9 to 16.4.6 and affected transitives. Clean `npm ci`, build, and `npm audit` now pass with 0 vulnerabilities. |
| AUD-02 | P1 | `server/scripts/migrations/migrate_startup_schema.py:11` | The first migration statement was `DROP TABLE IF EXISTS book_author CASCADE`, risking irreversible data loss. | Removed; regression test rejects `DROP` and `TRUNCATE` statements. |
| AUD-03 | P1 | `server/scripts/migrations/migrate_startup_schema.py:175` | Fresh-schema migration failed because the default settings insert omitted three non-null fields. | Added `max_renewals`, `sheet_sync_enabled`, and `sheet_sync_interval_days`. Migration succeeds twice on `libraryapp_migration_test`. |
| AUD-04 | P2 | `admin/services/identity/asgardeo-callback-service.ts:230` | Unhandled callback details were reflected in the browser query string. | Client gets a generic error; diagnostic detail remains server-side. |
| AUD-05 | P2 | `server/app/api/dependencies/token.py:34` | Bearer-protected routes did not declare an OpenAPI security scheme. | Added `HTTPBearer` security metadata and a schema regression test. |
| AUD-06 | P2 | `admin/app/login/page.tsx:51` | A user-controlled error value was decoded twice and malformed percent input could crash rendering. | Render the already-decoded URL parameter through React escaping; Chromium regression added. |
| AUD-07 | P3 | `admin/app/login/page.tsx:64` | Copyright year was hard-coded to 2025. | Uses the current year and is asserted in browser tests. |
| AUD-08 | P1 | `.github/workflows/dart.yml` | CI validated only Flutter, leaving backend, database, admin build, browser protection, and dependency auditing unchecked. | Replaced by three-job CI in `.github/workflows/ci.yml`. |
| AUD-09 | P2 | `server/requirements.txt` / test environment | Requested backend coverage command was not reproducible because `pytest-cov` was absent. | Added pinned `server/requirements-dev.txt`; coverage runs successfully. |
| AUD-10 | P2 open | Backend/content-sync and Flutter tests | Measured coverage is 77% backend and 19.8% Flutter, below the requested 90% critical-logic target. | Critical circulation is strongly covered, but content sync, auth failure branches, and mobile repositories remain priority gaps. |
| AUD-11 | P2 open | Asgardeo and Apple/iOS | Real tenant login, token expiry/refresh, iOS build/signing, and a physical-device session require external credentials/platforms. | Keep release conditional until staging verification is recorded. |

No tracked private key or non-example environment file was found. Local `.env*`, keystores, auth state, build output, and coverage output are ignored.

## Architecture observations

- FastAPI is the authoritative API and uses SQLAlchemy/PostgreSQL. Row locks, unique partial indexes, and transactions protect borrowing/reservation concurrency.
- Flutter uses Riverpod repositories and an authenticated HTTP client; OAuth authorization-code + PKCE is used without a mobile client secret.
- Next.js 16 App Router acts as an admin BFF. It stores tokens in `HttpOnly`, `SameSite=Lax` cookies, checks signed session metadata, and verifies admin roles server-side.
- Startup schema alteration and a hand-written migration coexist. This works in the tested schema but should eventually be consolidated into a versioned migration framework.

## Final status

| Component | Audit | Tests | Build | Security | Status |
|---|---|---|---|---|---|
| Flutter Mobile | Complete source/config review | 36 passed; 19.8% line coverage | Debug APK passed | Secure storage/PKCE reviewed; real tenant pending | Conditional |
| Next.js Admin | Complete source/render review | 8 Chromium smoke tests passed; 7/8 baseline cross-browser protection tests passed | Production build passed | 0 npm advisories; WebKit host dependency missing | Ready locally |
| FastAPI Backend | Complete source/API review | 165 passed; 77% coverage | Import/startup exercised | Authz/security/concurrency suites passed | Ready locally |
| PostgreSQL | Models, constraints, scripts reviewed | Disposable DB + migration twice passed | PostgreSQL 16 healthy | Destructive migration removed | Ready locally |
| Asgardeo Auth | Configuration and code paths reviewed | Mocked/local security tests passed | N/A | Real tenant E2E not executed | Conditional |
| Full Integration | Contracts and critical workflows reviewed | Mocked/local E2E passed | Components build | Live cross-platform E2E pending | Conditional |
| CI/CD | Rebuilt for all components | Workflow defined | All build gates included | npm audit included | Pending first GitHub run |

Release classification: **CONDITIONALLY READY**. Local critical paths are green and no known P0/P1 defect remains, but real Asgardeo staging E2E, iOS/device checks, the first CI run, and coverage improvement remain release gates.
