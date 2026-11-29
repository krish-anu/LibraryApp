# Production Readiness

Status: **CONDITIONALLY READY** as of 2026-11-27.

## Ready locally

- Backend, admin, and Android debug builds/tests pass.
- PostgreSQL concurrency protections and corrected migrations pass on disposable PostgreSQL 16.
- Critical/high admin dependency advisories are resolved.
- Backend role/scope/ownership enforcement, security middleware, and admin route protection pass automated tests.
- Environment templates separate secrets from source and require HTTPS/SSL-oriented production values.
- Three-component CI is defined, including coverage, audit, production build, browser smoke, and APK build.
- `make validate` provides a local aggregate validation entry point.

## Release gates still required

1. Run the new GitHub Actions workflow successfully on the target branch.
2. Execute live Asgardeo member/admin login, logout, expiry, refresh/re-authentication, invalid token, and role-change tests in staging.
3. Run full cross-platform book creation → discovery, borrow → return, and reservation scenarios with both real frontends against the staging database.
4. Complete iOS build/signing and Android/iOS physical-device accessibility/network-recovery checks.
5. Raise meaningful coverage in mobile repositories/screens and backend content sync; record an approved threshold.
6. Back up the staging database, rehearse restore, and adopt versioned migrations before production rollout.
7. Configure monitoring for API error rate/latency, database saturation, auth failures, scheduler failures, and client crash reporting.

## Deployment safeguards

- Never run load tests or seed scripts against production.
- Take and verify a database backup before schema changes.
- Set `ENVIRONMENT=production`, HTTPS API/app URLs, database `sslmode=require`, explicit CORS origins, trusted proxy CIDRs, strong `ADMIN_SESSION_SECRET`, and Asgardeo introspection credentials.
- Keep local asset serving disabled unless intentionally provisioned.
- Deploy backend migration, backend, admin, then mobile clients with rollback versions retained.

The repository must not be labeled fully release-ready until the live identity, staging E2E, CI, iOS/device, and operational gates above are evidenced.
