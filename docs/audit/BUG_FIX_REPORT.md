# Bug Fix Report

## Implemented fixes

| Fix | Before | After | Regression evidence |
|---|---|---|---|
| Admin dependency remediation | 18 advisories: 1 critical, 8 high, 9 moderate | Next.js 16.4.6 and updated transitives; zero advisories | `npm ci`, `npm audit --audit-level=high`, lint, type-check, build |
| Migration data safety | Migration deleted `book_author` with `CASCADE` | No destructive schema statements | `test_migration_safety.py` |
| Fresh database migration | Default settings insert violated non-null constraints | All required settings columns populated | Migration applied twice to `libraryapp_migration_test` |
| OAuth callback disclosure | Internal exception/cause returned in login query string | Generic user message; detail logged only on server | Type-check, build, Chromium auth smoke |
| OpenAPI auth accuracy | Protected endpoints lacked Bearer scheme in generated docs | `HTTPBearer` shown on protected operations | `test_openapi_security.py` |
| Login error stability | Double decoding could throw on `%` input | Safe React-rendered value | Chromium test with `/login?error=%25` |
| Login footer | Static 2025 | Current year | Chromium login assertion |
| CI coverage | Flutter-only | Backend/Postgres, admin/browser/audit, Flutter/APK jobs | Workflow syntax/source review; local equivalent commands passed |

## Test-fix-retest trace

1. Baseline backend: 162 passed.
2. Baseline Flutter: 36 passed; debug APK built.
3. Baseline admin: lint/type-check/build passed; dependency audit failed with 18 advisories.
4. Secure dependency update: clean install and audit returned zero advisories; production build passed on Next.js 16.4.6.
5. Migration verification initially failed on omitted `max_renewals`, then on omitted sheet-sync defaults. Both root causes were fixed.
6. Corrected migration applied twice successfully.
7. Backend regression suite after fixes: 165 passed; the coverage run measured 77%.
8. Final admin Chromium smoke: 8 passed, including the login regression.

No tests were deleted or weakened. Authentication, authorization, and database safety controls remain enabled.
