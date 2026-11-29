# Security Audit

## Controls verified

- Asgardeo access tokens are checked through userinfo; opaque-token scope/role metadata can be introspected server-side.
- Admin authorization is enforced in both the Next.js BFF and FastAPI. Member resources enforce subject ownership.
- OAuth uses state and authorization-code PKCE. Mobile has no embedded client secret.
- Admin cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` in production. Session metadata is HMAC-signed when the required production secret is configured.
- CORS rejects wildcard origins with credentials. Proxy headers are ignored unless explicitly enabled with trusted CIDRs.
- Request-body limits, rate limiting, image signature validation, security headers, parameterized SQLAlchemy queries, and restricted static extensions are present.
- Partial unique indexes and row locks prevent duplicate active loans/reservations under concurrency.

## Findings and remediation

| Severity | Finding | Result |
|---|---|---|
| P0 fixed | Critical/high npm advisories including vulnerable Next.js baseline | Updated lockfile; zero vulnerabilities after clean install |
| P1 fixed | Destructive `DROP TABLE ... CASCADE` in a runnable migration | Removed and guarded by regression test |
| P2 fixed | Internal OAuth callback exception details reflected to clients | Generic client error, server-side diagnostics retained |
| P2 fixed | OpenAPI did not describe Bearer authentication | `HTTPBearer` security scheme added |
| P2 open | Live issuer/audience/expiry behavior depends on actual Asgardeo tenant configuration | Verify against staging tokens before release |
| P2 open | No automated Python dependency advisory scanner in CI | Add `pip-audit` once dependency policy/allowlist is established |

Baseline security tests covered invalid tokens, permissions, IDOR/ownership, role separation, SQL injection payloads, rate limiting, middleware headers, and request-body size. No active scanning or load testing was run against production.

No tracked secret was found by filename/pattern review. Example files contain placeholders. Real `.env`, auth state, keystores, and local build data remain ignored.
