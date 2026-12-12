# Admin E2E Tests

The suite covers route protection and admin workflows. Authenticated tests
create signed test sessions and mock the backend APIs.

From the repository root:

| Command | Purpose |
| --- | --- |
| `make -C admin install` | Install npm dependencies |
| `make -C admin install-browsers` | Install the Playwright browsers |
| `make -C admin test` | Run the full browser suite |
| `make -C admin test-unauth` | Check unauthenticated route protection |
| `make -C admin test-auth-state` | Verify that a new browser context can restore a saved test session |

Playwright starts an isolated local Next.js server for the tests. To run a single
browser project, use `make -C admin test PLAYWRIGHT_ARGS=--project=chromium`.
