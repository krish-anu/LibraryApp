# API Integration Report

## Contract conventions

- Base URL: Flutter uses `SERVER_URL`; admin uses server-only `LIBRARY_API_BASE_URL`.
- Authentication: `Authorization: Bearer <access token>`. Admin BFF forwards its `HttpOnly` session token.
- Authorization: backend scopes plus admin role and subject ownership; frontend checks are not authoritative.
- Dates: API models use ISO dates/datetimes. PostgreSQL reservation queue timestamps are timezone-aware.
- Errors: FastAPI returns `detail`; the admin BFF preserves status and normalizes validation details.

## Endpoint matrix

“Member” means authenticated subject ownership is enforced. “Admin” means admin role plus the named manage/read scope.

| Routes | Backend handler | Access | Flutter | Admin | Expected errors / coverage |
|---|---|---|---|---|---|
| `GET /`, `GET /test-db` | `general.py` | Public health | No | No | DB failure; asset/general tests |
| `POST /auth/login`, `/auth/asgardeo/login` | `auth.py` | Valid Asgardeo token; member role | Yes | No | 400/401/403/503; auth tests |
| `POST /auth/login/credentials` | `auth.py` | Rate-limited app-native PKCE flow | Legacy/optional | No | 401/403/429/503; auth tests |
| `POST /auth/logout`, `/auth/register`; `GET /auth/debug/identity` | `auth.py` | Mixed public/token; registration rate-limited | Yes | No | 400/401/429/503; auth/security tests |
| `GET /books`, `/books/trending` | `books.py` | `books_read` | Yes | BFF | 401/403/503; book tests |
| `GET /books/recommended/{user_id}` | `books.py` | Member/admin ownership + `books_read` | Yes | No | 403/404; authz tests |
| `GET /books/{book_id}` | `books.py` | `books_read` | Yes | BFF | 404; book tests |
| `POST /books`; `PUT/DELETE /books/{book_id}` | `books.py` | Admin + `books_manage` | No | Yes | 403/404/409/422; book/admin tests |
| `GET /books/{book_id}/image` | `books.py` | Public image | Yes | Yes | 404/415; image tests |
| `PUT/DELETE /books/{book_id}/image` | `books.py` | Admin + `books_manage` | No | Yes | 403/404/413/415; image tests |
| `GET /categories`, `GET /categories/{id}` | `category.py` | `categories_read` | Yes | Yes | 401/403/404; category tests |
| `POST /categories`, `PUT/DELETE /categories/{id}` | `category.py` | Admin + `categories_manage` | No | Yes | 403/404/409/422; category tests |
| `GET /blogs`, `GET /blogs/{id}`; same for `/videos` | `content.py` | `content_read` | Yes | Yes | 403/404; content tests |
| `POST /blogs`, `PUT/DELETE /blogs/{id}`; same for `/videos` | `content.py` | Admin + `content_manage` | No | Yes | 403/404/422; content tests |
| `POST /content-sync/run` | `content_sync.py` | Admin + `content_manage` | No | Yes | 403/502/503; sheet-sync tests |
| `GET /dashboard` | `dashboard.py` | Admin + `dashboard_read` | No | Yes | 403/503; dashboard tests |
| All five `/favorites/{member_id}[/{book_id}]` GET/POST/DELETE routes | `favorites.py` | Member/admin ownership; read/manage scopes | Yes | No | 403/404/409; favorites/authz tests |
| `GET/POST /fines`, `GET/PUT/DELETE /fines/{fine_id}` | `fines.py` | Admin + fine scopes | No | Yes | 403/404/409/422; fine tests |
| `GET /fines/member/{member_id}`, `/summary` | `fines.py` | Member/admin ownership + `fines_read` | Yes | No | 403/404; fine/authz tests |
| `GET /loans`, `/active/details`, `/history` | `loans.py` | Admin + `loans_read` | No | Yes | 403; loan tests |
| `GET /loans/active?member_id=` | `loans.py` | Member/admin ownership + `loans_read` | Yes | No | 403; loan tests |
| `POST /loans/borrow` | `loans.py` | Member/admin ownership + `loans_manage` | Yes | No | 400/403/404/409; concurrency/critical-flow tests |
| `POST /loans/renew/{id}` | `loans.py` | Member/admin ownership + `loans_manage` | Yes | Yes | 403/404/409; renewal tests |
| `POST /loans/return/{id}` | `loans.py` | Admin + `loans_manage` | No | Yes | 403/404/409; return/fine tests |
| Six `/notifications` list/count/read/token routes | `notifications.py` | Subject + notification read/manage scopes | Yes | Yes | 403/404/422; notification tests |
| `GET /reservations`, `GET /reservations/{id}` | `reservations.py` | Admin list or owner/admin item | Yes | Limited | 403/404; reservation tests |
| `GET /reservations/member/{member_id}` | `reservations.py` | Owner/admin + `reservations_read` | Yes | No | 403; reservation/authz tests |
| `POST /reservations`, `DELETE /reservations/{id}` | `reservations.py` | Owner/admin + `reservations_manage` | Yes | No | 403/404/409/422; reservation/concurrency tests |
| `GET /settings` | `settings.py` | `settings_read` | Yes | Yes | 403; settings tests |
| `PUT/PATCH /settings` | `settings.py` | Admin + `settings_manage` | No | Yes | 403/422; settings tests |
| `GET/POST /users` | `users.py` | Admin + user scopes | No | Yes | 403/409/422; member tests |
| `GET /users/{id}`, `/by-member/{id}`, `/{id}/stats` | `users.py` | Owner/admin + `users_read` | Yes | Yes | 403/404; user/authz tests |
| `PUT /users/{id}` | `users.py` | Owner/admin + `users_manage` | Yes | Yes | 403/404/422; user tests |
| `DELETE /users/{id}` | `users.py` | Admin + `users_manage` | No | Yes | 403/404/409; member tests |
| `GET /users/{id}/profile-image` | `users.py` | Public image | Yes | Yes | 404; image tests |
| `PUT/DELETE /users/{id}/profile-image` | `users.py` | Owner/admin + `users_manage` | Yes | No | 403/404/413/415; image tests |

OpenAPI now declares the `HTTPBearer` scheme. FastAPI dependency-injected scope/role rules remain the detailed authority; route tests cover 401, 403, validation, conflict, and missing-resource cases.
