# Performance Report

## Evidence

- Existing backend performance tests passed inside the 164-test suite.
- Borrow/reservation queries use row locks for correctness and partial indexes for active-record lookups.
- Book relationships use `selectinload`, avoiding the primary catalogue N+1 pattern.
- User lists are paginated and capped at 100. Admin BFF disables caching for private API data.
- Next.js production build completed successfully; all application pages were generated without bundle/build failure.
- Flutter debug APK completed; lists and image loading passed current widget/integration checks.

## Remaining performance risks

- `GET /books` and several admin history endpoints return unpaginated collections. Large catalogues will increase DB, payload, and render cost (P2).
- Sheet sync is the lowest-covered backend subsystem and handles external I/O; representative large-sheet timing is still needed (P2).
- No production-equivalent dataset, APM trace, memory profile, or sustained concurrency benchmark was available. Existing performance tests are regression checks, not capacity certification.

Recommended next measurements: p50/p95/p99 API latency with 10k books and 100 concurrent readers, query plans for catalogue/search/history, Next.js bundle analysis, and Flutter profile-mode scrolling on a mid-range Android device.
