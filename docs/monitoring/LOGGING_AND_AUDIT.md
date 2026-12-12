# Logging, Audit Trail and Session Monitoring

This document covers the centralized audit log, application session/presence
tracking, structured technical logging, and the admin **Monitoring & Audit**
section of LibraryApp.

Contents:

1. [Architecture](#1-architecture)
2. [Database schema](#2-database-schema)
3. [Audit events](#3-audit-events)
4. [Session lifecycle and presence](#4-session-lifecycle-and-presence)
5. [Structured technical logging](#5-structured-technical-logging)
6. [API reference](#6-api-reference)
7. [Admin dashboard](#7-admin-dashboard)
8. [Mobile app integration](#8-mobile-app-integration)
9. [Configuration](#9-configuration)
10. [Migrations and deployment](#10-migrations-and-deployment)
11. [Security](#11-security)
12. [Retention](#12-retention)
13. [Testing](#13-testing)
14. [Known limitations](#14-known-limitations)

---

## 1. Architecture

The system has three separate streams. Each has a different purpose, storage
and retention period:

| Stream | Purpose | Storage | Written by |
| --- | --- | --- | --- |
| **Business audit log** | Who did what to which resource, with before/after values | `audit_logs` (PostgreSQL, append-only) | Backend routers via `app.services.audit` |
| **Application sessions** | Signed-in devices, presence, login/logout history | `user_sessions` (PostgreSQL) | `/sessions` API (mobile app, admin BFF) |
| **Technical logs** | Requests, errors, external failures, startup/shutdown | JSON lines on **stdout**; WARNING+ also in `system_log_events` | Python `logging` + request middleware |

Every request is logged to stdout. Only business events and, at a limited rate,
warnings and errors are stored in PostgreSQL. No Redis, Kafka or Elasticsearch
is needed: PostgreSQL plus stdout (collected by Docker/your log platform) is
enough for LibraryApp's load.

```mermaid
flowchart LR
    subgraph Clients
        M[Flutter mobile app]
        A[Next.js admin<br/>browser]
    end
    A -->|cookies| BFF[Next.js BFF<br/>app/api/*]
    M -->|Bearer token<br/>X-Session-ID, X-Client-*| API
    BFF -->|Bearer token<br/>X-Session-ID, X-Request-ID| API

    subgraph API[FastAPI backend]
        MW[RequestContextMiddleware<br/>request id, timing, failure audits]
        AUTH[verify_access_token<br/>+ RBAC dependencies]
        R[Routers<br/>books, loans, users ...]
        AUD[audit service<br/>record_event / record_independent_event]
        SES[sessions service]
        MON[monitoring queries]
        LOG[logging_config<br/>JSON formatter + DB handler]
        MAINT[maintenance scheduler<br/>expiry + retention]
    end
    MW --> AUTH --> R --> AUD
    R --> SES
    MW --> LOG
    AUD --> DB[(PostgreSQL<br/>audit_logs<br/>user_sessions<br/>system_log_events)]
    SES --> DB
    MON --> DB
    LOG -->|WARNING+, rate limited| DB
    LOG -->|all levels| OUT[[stdout JSON]]
    MAINT --> DB
    AUTH -->|userinfo / introspection| IDP[Asgardeo]
    M -->|App-Native Auth| IDP
    A -->|OIDC| IDP
```

### Request flow

1. `RequestContextMiddleware` (outermost ASGI middleware) creates a
   `RequestContext` in a `ContextVar`. It holds the request ID (taken from a
   valid `X-Request-ID` or generated), the method, the route, the client app
   and platform, and the claimed session ID.
2. Authorization dependencies (`require_admin_scope`, `require_scope`,
   `require_subject_or_admin`) call `bind_request_identity`. This records the
   verified user ID, role and display name in the context. Identity always
   comes from the verified token, never from headers or the request body.
3. Routers call `declare_audit_intent(action, resource_type, ...)` at the start
   and `record_event(db, ...)` just before `db.commit()`. The audit row is
   staged in the **same transaction**, so it is committed or rolled back
   together with the business change.
4. If the request ends with a status of 400 or higher and the router declared
   an intent, the middleware writes a **failure** audit row in its own
   transaction (`record_independent_event`). Because of this, a rolled-back
   operation still leaves a "failure" record. A 403 for a known user is
   recorded as `security.access_denied`, with a rate limit.
5. The middleware writes one `http.request` log line with the method, the
   normalized route, the status, the duration in ms, the request ID and the
   user ID. It returns `X-Request-ID` to the caller.

```mermaid
sequenceDiagram
    participant C as Client
    participant MW as RequestContextMiddleware
    participant D as Auth dependency
    participant R as Router
    participant DB as PostgreSQL
    C->>MW: POST /loans (Bearer, X-Request-ID)
    MW->>MW: create RequestContext
    MW->>D: verify token
    D->>MW: bind user_id / role
    MW->>R: handler
    R->>R: declare_audit_intent(loan.borrowed)
    R->>DB: INSERT loan + INSERT audit_logs (same txn)
    alt success
        R->>DB: COMMIT
        R-->>MW: 201
    else business error
        R->>DB: ROLLBACK (no success audit persisted)
        R-->>MW: 409
        MW->>DB: INSERT audit_logs status=failure (own txn)
    end
    MW-->>C: response + X-Request-ID
    MW->>MW: log http.request (stdout JSON)
```

### Code map

| Concern | Location |
| --- | --- |
| Request context, headers | `server/app/core/request_context.py` |
| Redaction and sanitization | `server/app/core/redaction.py` |
| JSON logging, DB log handler | `server/app/core/logging_config.py` |
| Request middleware | `server/app/core/request_logging.py` |
| Settings (env) | `server/app/core/monitoring_config.py` |
| ORM models and triggers | `server/app/models/monitoring.py` |
| Idempotent DDL | `server/app/db/monitoring_schema.py` |
| Event catalog | `server/app/services/audit/events.py` |
| Audit writer | `server/app/services/audit/service.py` |
| Session service | `server/app/services/sessions/service.py` |
| Query layer / CSV | `server/app/services/monitoring/queries.py` |
| Expiry and retention job | `server/app/services/monitoring/maintenance.py` |
| APIs | `server/app/routers/sessions.py`, `server/app/routers/monitoring.py` |
| Admin BFF | `admin/services/monitoring/*`, `admin/app/api/monitoring/*` |
| Admin UI | `admin/app/(dashboard)/monitoring/*`, `admin/components/monitoring/*` |
| Mobile | `client/lib/core/services/session_tracking_service.dart` |

---

## 2. Database schema

The schema has no foreign keys to `users`. History therefore stays intact when
users, books or loans are deleted. `actor_name` and `user_role` are copied into
each row when it is written.

### `audit_logs` (append-only)

| Column | Type | Notes |
| --- | --- | --- |
| `id` | text (UUID) | Unique event ID |
| `occurred_at` | timestamptz | UTC, defaults to `now()` |
| `user_id` | text | Actor (verified identity); null for anonymous/system |
| `user_role` | text | Role at the time: `admin`, `member`, `user`, `system` |
| `actor_name` | text | Display name at the time |
| `action` | text | e.g. `loan.borrowed` (see §3) |
| `resource_type` / `resource_id` | text | e.g. `book` / `b-123` |
| `subject_user_id` | text | User affected (e.g. borrower when an admin issues a loan) |
| `description` | text | Human-readable summary (sanitized) |
| `previous_values` / `new_values` | JSONB | Allowlisted fields only, redacted |
| `status` | text | `success` or `failure` (CHECK constraint) |
| `failure_reason` | text | Sanitized |
| `request_id` | text | Correlation ID (matches the stdout logs and `X-Request-ID`) |
| `source` | text | `mobile`, `admin`, `api`, `system` |
| `platform` | text | `android`, `ios`, `web`, ... |
| `session_id` | text | `user_sessions.id`, only when verified to belong to the actor |
| `ip_address` | text | Client IP as seen by the API |
| `metadata` | JSONB | Sanitized extra context |

Indexes: `occurred_at`, `(user_id, occurred_at)`, `(action, occurred_at)`,
`(resource_type, resource_id)`, `(status, occurred_at)`,
`(subject_user_id, occurred_at)`, `session_id`, `request_id`.

**Immutability** is enforced in three places:

* A PostgreSQL trigger `audit_logs_append_only` rejects `UPDATE` and `DELETE`.
  A second trigger, `audit_logs_no_truncate`, rejects `TRUNCATE`. Both raise
  `insufficient_privilege`.
* The retention job may delete expired rows, but only inside a transaction
  that runs `SET LOCAL libraryapp.audit_purge = 'on'`.
* The ORM `before_update` and `before_delete` listeners raise `PermissionError`.

### `user_sessions`

| Column | Notes |
| --- | --- |
| `id` | Server session ID (returned to the client, used as `X-Session-ID`) |
| `user_id`, `user_role`, `actor_name` | From the verified token |
| `client_session_id` | Random ID created by the client at sign-in and reused until sign-out |
| `app_source`, `platform`, `device_name`, `device_model`, `os_version`, `app_version`, `user_agent`, `ip_address` | Descriptive only |
| `status` | `active`, `logged_out`, `expired` |
| `started_at`, `last_seen_at`, `expires_at`, `ended_at`, `end_reason` | Lifecycle |
| `heartbeat_count` | Number of heartbeat writes |

A partial unique index `uq_user_sessions_active_client (user_id,
client_session_id) WHERE status = 'active'` guarantees **one active session per
device sign-in**. Registration is a single
`INSERT ... ON CONFLICT ... DO UPDATE`, so concurrent registrations, token
refreshes and app restores never create duplicates. Other indexes:
`(user_id, started_at)`, `(status, last_seen_at)`, `expires_at` (partial,
active only), `started_at`.

### `system_log_events`

Stores WARNING and higher technical events: level, logger, message, event,
request ID, user ID, method, path, status code, exception type, instance and
metadata. Stack traces are **not** stored here. They exist only in the stdout
JSON logs.

---

## 3. Audit events

The catalog is available at runtime from `GET /monitoring/events`.
`server/app/services/audit/events.py` is the source of truth.

| Area | Actions |
| --- | --- |
| Accounts | `user.registered`, `user.provisioned`, `user.account_linked`, `user.created`, `user.updated`, `user.profile_updated`, `user.deleted`, `user.profile_image_updated`, `user.profile_image_deleted`, `user.role_changed` |
| Authentication | `auth.login`, `auth.login_failed`, `auth.logout`, `session.restored`, `session.expired` |
| Catalog | `book.created/updated/deleted/image_updated/image_deleted`, `category.created/updated/deleted`, `blog.*`, `video.*`, `content_sync.run` |
| Circulation | `loan.borrowed`, `loan.returned`, `loan.renewed`, `reservation.created`, `reservation.cancelled`, `reservation.ready`, `reservation.fulfilled` |
| Fines | `fine.created`, `fine.auto_assessed`, `fine.payment_recorded`, `fine.waived`, `fine.status_changed`, `fine.deleted` |
| Member actions | `favorite.added`, `favorite.removed` |
| Notifications | `notification.created`, `notification.read_all`, `notification.device_registered`, `notification.device_removed` |
| Configuration | `settings.updated` (with a diff of the changed settings) |
| Security | `security.access_denied` |
| Audit access | `audit.exported`, `audit.record_viewed`, `audit.user_history_viewed` |

Notes:

* `user.role_changed` is recorded when a user's role, as derived from the
  verified token at session registration, differs from their previous session.
  Roles and groups are managed in Asgardeo. LibraryApp sees the change only on
  the user's next sign-in.
* Updates store the **diff** of allowlisted fields only (for example,
  `BOOK_AUDIT_FIELDS` and `USER_AUDIT_FIELDS`), never the whole row.
* LibraryApp has no orders or payment-card features, so there are no
  order/payment events. Fine payments are recorded as `fine.payment_recorded`
  with the amount only.

---

### User IDs, member numbers and account linking

* `users.id` is the Asgardeo subject (`sub`) for everyone who has signed in.
  Members created in the admin portal get a random UUID until they sign in.
* Every member gets a short card number, `member_id`, formatted as `M` plus
  8 hex characters (for example `M3F9A12BC`). A partial unique index enforces
  uniqueness. The migration replaced older numbers that were equal to the
  Asgardeo ID. `users.account_origin` records where a row came from: `admin`
  or `identity_provider`.
* **Linking:** on a member's first sign-in, if no row exists for their `sub`
  but exactly one `admin`-origin record has the same email, that record is
  moved under the `sub` in one transaction. The move covers loans,
  reservations, fines, payments, favorites, device tokens, notifications and
  sessions, and the member keeps their card number. A `user.account_linked`
  event stores the previous ID, and the User Activity view follows it, because
  older audit rows keep the old ID.
* `ACCOUNT_LINK_BY_EMAIL` controls linking:
  * `verified` (default): link only when Asgardeo sends `email_verified=true`.
    In Asgardeo, add the *Email Verified* attribute to the mobile
    application's user attributes so the claim is sent.
  * `trusted`: link without the claim. Use this only if Asgardeo requires
    email confirmation before an account can sign in.
  * `off`: never link.

  Records that already belong to another sign-in account, and emails shared by
  several admin records, are never linked.

## 4. Session lifecycle and presence

A session is **presence**, not authentication. Asgardeo tokens remain the only
authority for access. Removing a `user_sessions` row never signs anyone out,
and an active session row never grants access.

### Lifecycle

```mermaid
stateDiagram-v2
    [*] --> active: POST /sessions (reason=login)\naudit auth.login
    active --> active: heartbeat (foreground, every 60s)
    active --> active: token refresh / app restore\n(same client_session_id, no new row)
    active --> logged_out: POST /sessions/{id}/logout\naudit auth.logout
    active --> expired: no heartbeat for SESSION_IDLE_TIMEOUT_MINUTES\naudit session.expired
    expired --> [*]
    logged_out --> [*]
    expired --> active: client heartbeat gets 410 →\nregisters again (reason=restore)\naudit session.restored
```

```mermaid
sequenceDiagram
    participant App as Mobile app
    participant IdP as Asgardeo
    participant API as Backend
    App->>IdP: App-Native Auth (username/password)
    IdP-->>App: access + refresh token
    App->>API: POST /auth/login (sync user)
    App->>API: POST /sessions {client_session_id, platform, reason: login}
    API->>API: verify token → user_id; upsert active session
    API-->>App: {session.id, heartbeat_interval_seconds}
    loop every 60s while in foreground
        App->>API: POST /sessions/{id}/heartbeat
        API-->>App: 200 {presence, next_heartbeat_seconds}
    end
    Note over App: paused / hidden: timer stops, no background traffic
    App->>API: POST /sessions/{id}/logout (before token revocation)
    API-->>App: {status: logged_out}
    App->>API: POST /auth/logout (revoke)
```

### Presence calculation

Presence is **derived at read time** from `last_seen_at`. It is never stored,
so it cannot go stale:

| Presence | Rule (defaults) |
| --- | --- |
| `online` | status `active`, not expired, last heartbeat ≤ `PRESENCE_ONLINE_SECONDS` (120 s) |
| `away` | last heartbeat ≤ `PRESENCE_AWAY_SECONDS` (300 s) |
| `offline` | still signed in, but no heartbeat for more than 300 s |
| `logged_out` | explicit sign-out |
| `expired` | idle timeout reached, or `expires_at` passed |

How common cases are handled:

* **App closed, killed or backgrounded; network lost; browser tab closed.**
  Heartbeats stop, so the user moves to away, then offline, then (after the
  idle timeout) expired. No client "goodbye" call is needed.
* **Token refresh.** The same `client_session_id` keeps the same server
  session.
* **Concurrent devices.** Each device has its own `client_session_id`, and
  signing out on one does not affect the others.
* **Heartbeat throttling.** The UPDATE is conditional
  (`last_seen_at < now - SESSION_HEARTBEAT_MIN_WRITE_SECONDS`), so bursts of
  heartbeats cost at most one row write.
* **Impersonation.** Heartbeat and logout look sessions up by
  `(id, user_id = verified user)`. Another user's session ID returns 404, and
  the attempt is audited as `security.access_denied`. `X-Session-ID` is
  attached to audit rows only after it is verified to belong to the actor.
* **Idle expiry.** The maintenance job marks idle sessions `expired` with
  `FOR UPDATE SKIP LOCKED` under a PostgreSQL advisory lock, so only one API
  instance does the work. Idle sessions of a user are also expired lazily when
  that user registers a new session.

---

## 5. Structured technical logging

* `configure_logging()` installs a JSON formatter on the root logger.
  Uvicorn's loggers are routed through it. Each line includes the UTC
  `timestamp`, `level`, `logger`, `message`, `instance`, the request context
  (`request_id`, `user_id`, `method`, `route`) and any `extra` fields. All of
  these are redacted.
* Each request produces one `http.request` line. Successful requests log at
  INFO. 401 and 403 log at WARNING, together with a `security.unauthenticated`
  or `security.forbidden` event. 5xx logs at ERROR with the exception type and
  a redacted stack trace.
* Categories in `event` / `error_category`: `database` (SQLAlchemy errors),
  `external_service.failure` (Asgardeo userinfo/introspection failures),
  `background_task.failed` (sheet sync, maintenance), and `app.startup`,
  `app.shutdown` and `app.schema_init_failed` (CRITICAL).
* Unhandled exceptions return
  `{"detail": "Internal server error", "request_id": "..."}`. Internals are
  never returned to the client.
* `DatabaseLogHandler` copies WARNING and higher records to
  `system_log_events` through a bounded queue (1000 entries) and a background
  thread. It is rate-limited (`SYSTEM_LOG_DB_MAX_PER_MINUTE`), skips
  SQLAlchemy's own loggers to avoid loops, and falls back to stderr if the
  database is unavailable. Logging therefore never blocks or fails a request.
* Business audit rows and technical logs are kept separate. The admin
  **System Logs** tab shows only `system_log_events`.

Log levels: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` via `LOG_LEVEL`.

---

## 6. API reference

Every endpoint requires a valid Asgardeo bearer token. Optional request
headers: `X-Request-ID` (8–64 chars `[A-Za-z0-9._:-]`), `X-Session-ID`,
`X-Client-App` (`mobile|admin|api`) and `X-Client-Platform`. Responses
include `X-Request-ID`.

### Sessions (any signed-in user, own sessions only)

| Method | Path | Description |
| --- | --- | --- |
| POST | `/sessions` | Register or resume a session. Body: `client_session_id` (8–64 `[A-Za-z0-9-]`), `platform`, `app_source`, `device_name`, `device_model`, `os_version`, `app_version`, `reason` (`login`/`restore`). Returns `{session, created, heartbeat_interval_seconds, presence_online_seconds, presence_away_seconds}` |
| POST | `/sessions/{id}/heartbeat` | Update last-active. Returns `404` if unknown or not yours, and `410` if logged out or expired |
| POST | `/sessions/{id}/logout` | End this session only. Idempotent |
| GET | `/sessions/me` | Your sessions |

### Monitoring (admins with an audit read scope; export needs an export scope)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/monitoring/config` | Thresholds and retention settings |
| GET | `/monitoring/events` | Event catalog |
| GET | `/monitoring/overview?tz_offset_minutes=&trend_days=` | Online/away counts, sessions by platform, today's counts, recent admin activity and errors, daily trend |
| GET | `/monitoring/audit-logs` | List/search audit logs |
| GET | `/monitoring/audit-logs/{id}` | Detail with previous/new values and metadata (audited as `audit.record_viewed`) |
| GET | `/monitoring/audit-logs/export` | CSV export of the current filter, capped at `AUDIT_EXPORT_MAX_ROWS` (audited as `audit.exported`) |
| GET | `/monitoring/login-history` | `auth.*` and `session.*` events |
| GET | `/monitoring/users/{user_id}/activity` | Actions by **or** affecting a user (first page audited as `audit.user_history_viewed`) |
| GET | `/monitoring/active-users` | Active sessions with presence |
| GET | `/monitoring/sessions` | All sessions (`status=active|logged_out|expired`) |
| GET | `/monitoring/system-logs` | Persisted WARNING+ technical events |

Audit filters: `user_id`, `user_role`, `action` (a value ending in `.` or `*`
matches a prefix, e.g. `loan.`), `resource_type`, `resource_id`, `status`,
`source`, `platform`, `session_id`, `request_id`, `date_from`, `date_to`
(ISO-8601) and `search`. Paging: `page`, `limit` (≤100), `sort`
(`occurred_at|action|user_id|user_role|resource_type|status`), `order`
(`asc|desc`).

Session filters: `user_id`, `status`, `presence` (`online|away|offline`),
`platform`, `source`, `user_role`, `date_from`, `date_to` and `search`. Sort
by `started_at|last_seen_at|ended_at|platform|status`.

System-log filters: `level` (repeatable), `logger`, `event`, `request_id`,
`date_from`, `date_to`, `search`, `page`, `limit` and `order`.

Lists return `{"data": [...], "totalCount": N, "pagination": {page, limit, total}}`.

---

## 7. Admin dashboard

The sidebar has a new **Monitoring & Audit** entry (`/monitoring`) with six
tabs:

| Tab | Data | Refresh |
| --- | --- | --- |
| Overview | Counters, 14-day trend chart, recent admin activity, recent errors | 30 s |
| Activity Logs | Filterable/searchable audit log, detail modal with diff, CSV export | 30 s |
| Active Users | Signed-in sessions with presence, device and duration | 15 s |
| Login History | Sign-in/out/failed/expired events plus a sessions-by-device table | 30 s |
| User Activity | Pick a user, then see their sessions and full activity timeline | manual (viewing is audited) |
| System Logs | WARNING+ technical events, filter by level/request ID/date | 30 s |

Polling pauses while the browser tab is hidden. All data goes through the BFF
(`/api/monitoring/*`). The BFF checks the admin session, forwards only
allowlisted query parameters, and never exposes the bearer token to the
browser.

**Admin sessions.** After the OIDC callback, the BFF registers an `admin`/`web`
session and stores its ID in the httpOnly cookie `library_app_session`.
`SessionHeartbeat`, mounted in the dashboard layout, sends a heartbeat every
60 s while the tab is visible. The BFF re-registers the session if the backend
returns 404 or 410. Logging out ends the session before revoking tokens. The
BFF adds `X-Client-App: admin`, `X-Client-Platform: web`, `X-Request-ID` and
`X-Session-ID` to every backend call.

---

## 8. Mobile app integration

`SessionTrackingService` (`client/lib/core/services/session_tracking_service.dart`):

* After a successful sign-in (`login`) or session restore at startup
  (`restore`), it registers with a random 128-bit `client_session_id` stored
  in secure storage. The server session ID is also stored.
* While the app is in the foreground (`AppLifecycleState.resumed`), it sends a
  heartbeat every 60 s, or at the server-provided interval (bounded to
  15–3600 s). When the app becomes inactive, hidden, paused or detached, the
  timer stops; there are no background heartbeats. On resume it sends one
  heartbeat immediately.
* A 404 or 410 response means the server ended the session; the service
  registers again with `reason=restore`. Network errors and timeouts are
  ignored until the next tick, and the user never sees them.
* On logout, `end()` runs before token revocation, because the token must
  still be valid. A registration still in flight during sign-out is closed
  when it returns.
* When the session expires (tokens rejected), `clearLocal()` forgets the IDs
  without calling the API, and the backend idle-expires the session.
* `AuthenticatedHttpClient.configureContextHeaders` adds `X-Client-App: mobile`,
  `X-Client-Platform` and `X-Session-ID` to every authenticated request, so
  business audits are attributed to the device session.
* Business events are always generated by the backend. The app sends no audit
  events.

App version: pass `--dart-define=APP_VERSION=1.2.3` to include it in session
metadata. No extra device-info plugins were added.

---

## 9. Configuration

Backend environment variables (also listed in `server/.env.*.example`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `LOG_LEVEL` | `INFO` | Root log level |
| `LOG_FORMAT` | `json` | `json` or `text` |
| `LOG_UVICORN_ACCESS` | `false` | Keep uvicorn's own access log (the middleware already logs requests) |
| `REQUEST_LOG_EXCLUDE_PATHS` | `/favicon.ico` | Comma-separated paths not logged |
| `SYSTEM_LOG_DB_ENABLED` | `true` | Persist WARNING+ to `system_log_events` |
| `SYSTEM_LOG_DB_LEVEL` | `WARNING` | Minimum level persisted |
| `SYSTEM_LOG_DB_MAX_PER_MINUTE` | `120` | Rate limit for persisted logs |
| `SESSION_HEARTBEAT_INTERVAL_SECONDS` | `60` | Interval suggested to clients |
| `SESSION_HEARTBEAT_MIN_WRITE_SECONDS` | `30` | Minimum time between heartbeat writes |
| `PRESENCE_ONLINE_SECONDS` | `120` | Online threshold |
| `PRESENCE_AWAY_SECONDS` | `300` | Away threshold; offline after this |
| `SESSION_IDLE_TIMEOUT_MINUTES` | `1440` | Mark a session expired after this long without a heartbeat |
| `AUDIT_RETENTION_DAYS` | `365` | `0` keeps audit logs forever |
| `SESSION_RETENTION_DAYS` | `180` | Ended sessions only |
| `SYSTEM_LOG_RETENTION_DAYS` | `30` | |
| `MONITORING_MAINTENANCE_ENABLED` | `true` | Background expiry and retention job |
| `MONITORING_MAINTENANCE_INTERVAL_SECONDS` | `300` | Expiry runs every cycle; purge every 12th cycle |
| `AUDIT_FAILURE_MAX_PER_MINUTE` | `300` | Rate limit for independent failure/denied audits per instance |
| `AUDIT_EXPORT_MAX_ROWS` | `10000` | CSV export cap |
| `AUDIT_READ_SCOPES` | `audit_read,users_read` | Any of these admin scopes can read monitoring data |
| `AUDIT_EXPORT_SCOPES` | `audit_export,users_manage` | Any of these admin scopes can export CSV |
| `AUDIT_NOTIFICATIONS` | `true` | Audit `notification.created` |

To restrict audit access to dedicated scopes, create `audit_read` and
`audit_export` scopes in Asgardeo, assign them to the right admin roles, add
them to the admin app's `ASGARDEO_SCOPE`, then set
`AUDIT_READ_SCOPES=audit_read` and `AUDIT_EXPORT_SCOPES=audit_export`.

The admin app needs no new variables.

---

## 10. Migrations and deployment

There is no Alembic. The schema is created idempotently:

* **On API startup**, `lifespan` runs `Base.metadata.create_all` and then
  `MONITORING_MIGRATION_STATEMENTS`, which uses `CREATE TABLE IF NOT EXISTS`,
  `CREATE INDEX IF NOT EXISTS` and `CREATE OR REPLACE` for the trigger
  functions and triggers.
* **Explicitly**, the existing migration script includes the same statements:

```bash
make -C server migrate      # runs scripts/migrations/migrate_startup_schema.py
```

None of the statements drop or truncate data, and running them repeatedly is
safe. Existing tables are not changed, apart from adding new tables, indexes
and triggers.

Deployment notes:

* Run several API instances safely: maintenance uses
  `pg_try_advisory_xact_lock`, and session upserts are atomic.
* Collect stdout (Docker logging driver, CloudWatch, Loki, etc.) for the full
  technical log. Keep its retention in line with `SYSTEM_LOG_RETENTION_DAYS`.
* Behind a reverse proxy, run uvicorn with `--proxy-headers
  --forwarded-allow-ips=<proxy>` so `ip_address` shows real client IPs.
* To keep the application database user from bypassing the immutability
  trigger, do not grant it ownership of `audit_logs` in production. See §11.

---

## 11. Security

* **Never logged or stored:** passwords, access/refresh/ID tokens,
  `Authorization` headers, cookies, API keys, secrets, FCM device tokens,
  payment card numbers or CVV. `redaction.py` removes them by key name
  (`password`, `token`, `secret`, `authorization`, `cookie`, `api_key`,
  `card_number`, `cvv`, `code_verifier`, ...), by pattern (bearer strings,
  JWTs, `key=value` secrets) and by Luhn-validated card numbers. This applies
  to audit values and metadata, log messages, log extras and exception
  messages.
* **Allowlisted diffs:** `previous_values` and `new_values` contain only
  explicitly listed fields. User emails in failed-registration and failed-login
  records are masked (`j***@example.com`).
* **Log injection:** CR/LF and control characters are stripped, and text is
  truncated to 1000 characters.
* **CSV injection:** cells starting with `= + - @` or a tab/CR are prefixed
  with `'`.
* **Access control:** monitoring endpoints require admin identity plus a
  configurable scope. Export needs a stronger scope. Session endpoints only
  touch the caller's own sessions. Identity is never taken from client input.
* **Auditing audit access:** viewing a record, viewing a user's history, and
  exporting are recorded, including the export filters.
* **Rate limits:** denied-access and failure audits and persisted system logs
  are rate-limited per instance, so the database cannot be flooded through
  them. Unauthenticated 401s are never written to `audit_logs`. They appear
  only as rate-limited `security.unauthenticated` warnings in the technical
  logs.
* **Append-only:** enforced by the triggers and ORM guards described in §2.
  A database superuser or table owner can still disable triggers. For strong
  tamper evidence, ship stdout logs to an external write-once store.
* The admin `library_app_session` cookie is httpOnly, `SameSite=Lax`, and
  Secure in production. It holds only an opaque session ID.

---

## 12. Retention

`MonitoringMaintenanceScheduler` runs on each API instance. Only one instance
does the work at a time, because of the advisory lock.

* Every `MONITORING_MAINTENANCE_INTERVAL_SECONDS`: idle active sessions are
  marked `expired` and `session.expired` is audited.
* Every 12th cycle (about hourly by default): batched deletion of audit rows
  older than `AUDIT_RETENTION_DAYS` (using the purge setting), **ended**
  sessions older than `SESSION_RETENTION_DAYS`, and system logs older than
  `SYSTEM_LOG_RETENTION_DAYS`. Active sessions are never purged.
* A retention value of `0` disables deletion for that table.

---

## 13. Testing

```bash
# Backend (needs the test PostgreSQL; see server/Makefile)
make -C server test
# Only the monitoring suites
cd server && .venv/bin/pytest tests/api/monitoring tests/unit/monitoring \
  tests/integration/database/test_monitoring_schema.py -q

# Admin
make -C admin lint typecheck build
./admin/node_modules/.bin/playwright test tests/e2e/monitoring   # from admin/

# Mobile
make -C client validate
```

Coverage includes:

* Session registration, heartbeat, throttling, logout and expiry.
* Presence transitions and multi-device sessions.
* No duplicate sessions on token refresh, restore, or concurrent registration.
* Impersonation attempts.
* Audits for login/logout and login failures, books, reservations, loans,
  fines, users, settings and notifications.
* Failure audits after rollback.
* Unauthorized access to monitoring APIs, filters, pagination, CSV export and
  CSV escaping.
* Immutability: UPDATE, DELETE and TRUNCATE are blocked.
* Redaction and log-injection handling.
* Migration idempotency, retention purge, and persistence of the database log
  handler.
* Flutter session lifecycle with fake API and storage.
* Admin pages via Playwright with mocked APIs.

---

## 14. Known limitations

* **Asgardeo-side events are not visible.** The mobile app authenticates
  directly with Asgardeo (App-Native Auth). Wrong passwords, MFA failures,
  account lockouts, password changes and password resets done in Asgardeo
  never reach the backend. They are not recorded in `audit_logs`; use
  Asgardeo's own audit logs for them. The backend records the failures it can
  observe: the credential login API, role/app rejections and backend sync
  failures.
* **Role changes are detected late.** LibraryApp sees role changes made in
  Asgardeo only on the user's next session registration.
* **Token revocation in Asgardeo does not end sessions immediately.** The
  session becomes offline and then expires through the idle timeout. Its next
  API call fails authentication as usual.
* **Presence is approximate.** It is accurate to the heartbeat interval plus
  the threshold. iOS and Android may suspend apps without notice, which the
  away/offline thresholds cover by design.
* **Admin session IPs.** For admin sessions the backend sees the Next.js
  server's IP unless forwarded headers are trusted. Configure proxy headers if
  the client IP matters.
* **Rate limits are per instance.** With N instances, the effective limits
  are N times the configured values.
* **Table owners can bypass immutability.** A database owner or superuser can
  still disable the triggers. Use separate database roles and external log
  archival when strong tamper resistance is required.
* **Mobile device details are minimal.** No device-model plugin was added, to
  avoid new dependencies. The mobile app sends platform and (optionally) app
  version only.
