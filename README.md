# LibraryApp

LibraryApp is a full-stack library management system:

- `server/` — FastAPI and SQLAlchemy API backed by PostgreSQL.
- `client/` — Flutter/Riverpod mobile application for library members.
- `admin/` — Next.js App Router administration dashboard.

FastAPI is the authoritative business/data layer. Both clients authenticate with Asgardeo. PostgreSQL stores catalogue, membership, circulation, reservations, fines, content, notifications, and settings.

## Requirements

- Python 3.11+
- PostgreSQL 16 (or Docker)
- Flutter stable
- Node.js 22 and npm

## Backend

```bash
cd server
cp .env.local.example .env.local
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Configure either `DATABASE_URL` or `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, and `DB_NAME`. Set the Asgardeo values described in `server/.env.local.example`.

Start PostgreSQL with Docker and run the API:

```bash
docker compose up -d postgres
python scripts/migrations/migrate_startup_schema.py
make dev ENV_FILE=.env.local
```

The API is available at `http://127.0.0.1:8000`. Check `/`, `/test-db`, and `/docs`.

Seed only a local/development database:

```bash
python scripts/seeding/seed_db.py
```

Never run the seed script or load tests against production.

## Flutter mobile app

```bash
cd client
flutter pub get
flutter run \
  --dart-define=SERVER_URL=http://10.0.2.2:8000 \
  --dart-define=ASGARDEO_CLIENT_ID=your-public-client-id \
  --dart-define=ASGARDEO_BASE_URL=https://api.<region>.asgardeo.io/t/<org-name>
```

Use `http://10.0.2.2:8000` from an Android emulator. For a USB-connected Android device, run `adb reverse tcp:8000 tcp:8000` and use `http://127.0.0.1:8000`. A device on Wi-Fi must use the development machine's LAN address.

`ASGARDEO_BASE_URL` is the tenant base URL only; do not append an OAuth endpoint. Optional values such as `ASGARDEO_REDIRECT_URL` are documented in `client/README.md`.

## Admin dashboard

```bash
cd admin
cp .env.local.example .env.local
npm ci
npm run dev
```

The dashboard runs at `http://localhost:3000`. At minimum, configure:

```env
LIBRARY_API_BASE_URL=http://127.0.0.1:8000
NEXT_PUBLIC_APP_URL=http://localhost:3000
```

Also set the Asgardeo authorization, token, userinfo, client, scope, admin-role, and session-secret values from `admin/.env.local.example`.

## Architecture

- `server/app/routers/` contains the HTTP API.
- `server/app/models/` and `server/app/pydantic_schemas/` define persistence and contracts.
- `server/scripts/migrations/` contains the current idempotent schema migration.
- `client/lib/data/repository/` is the Flutter API boundary; Riverpod coordinates state.
- `admin/app/api/` is a server-side BFF over `admin/services/`; browser code never receives the admin access-token cookie.
- `.github/workflows/ci.yml` validates backend/PostgreSQL, admin/browser/dependency audit, and Flutter/APK jobs.

## Validation and tests

Start the disposable PostgreSQL service, then run the aggregate suite:

```bash
cd server
docker compose up -d postgres
cd ..
make validate
```

Individual commands:

```bash
# Backend
cd server
TEST_DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:15432/libraryapp_test \
  .venv/bin/python -m pytest tests --ignore=tests/live_auth \
  --cov=app --cov=services --cov-report=term-missing

# Flutter
cd client
flutter analyze
flutter test --coverage
flutter build apk --debug \
  --dart-define=SERVER_URL=http://10.0.2.2:8000 \
  --dart-define=ASGARDEO_CLIENT_ID=your-public-client-id \
  --dart-define=ASGARDEO_BASE_URL=https://api.<region>.asgardeo.io/t/<org-name>

# Admin
cd admin
npm run lint
npx tsc --noEmit
npm run build
npm audit --audit-level=high
npx playwright test
```

Live Asgardeo tests require explicit staging credentials and are intentionally separate. iOS builds require macOS/Xcode and signing configuration.

## Production checklist

- Use HTTPS URLs, database TLS (`sslmode=require`), explicit CORS origins, trusted proxy CIDRs, and a strong `ADMIN_SESSION_SECRET`.
- Configure Asgardeo introspection credentials and verify member/admin role claims in staging.
- Back up and rehearse restoration before schema changes; apply migrations to a disposable copy first.
- Run CI, staging cross-platform journeys, physical-device accessibility/network checks, and monitoring checks before rollout.
- Do not commit `.env` files, auth state, private keys, keystores, database dumps, or build artifacts.

Detailed evidence and remaining release gates:

- [Project audit](docs/audit/PROJECT_AUDIT.md)
- [Bug fixes](docs/audit/BUG_FIX_REPORT.md)
- [API integration](docs/audit/API_INTEGRATION_REPORT.md)
- [Security](docs/audit/SECURITY_AUDIT.md)
- [UI/UX](docs/audit/UI_UX_REVIEW.md)
- [Tests](docs/audit/TEST_REPORT.md)
- [Performance](docs/audit/PERFORMANCE_REPORT.md)
- [Production readiness](docs/audit/PRODUCTION_READINESS.md)

## Troubleshooting

- Mobile timeouts: verify the platform-specific API host above and check `curl http://127.0.0.1:8000/`.
- Backend `401` or `503`: verify the access token, `ASGARDEO_BASE_URL`, scopes, and outbound access to userinfo/introspection.
- Backend startup failure: verify PostgreSQL, environment selection, and database TLS/credentials.
- Admin redirect loop: verify `NEXT_PUBLIC_APP_URL`, callback URL registration, admin role claims, and `ADMIN_SESSION_SECRET`.
- Playwright WebKit launch failure on Linux: install the host dependencies printed by `npx playwright install-deps`.
