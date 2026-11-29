# UI/UX Review

## Admin dashboard

The rendered login page was inspected in Chromium at 1280×720 after authentication-state loading. It has clear hierarchy, a focused single action, sufficient spacing, branded contrast, and an accessible button label. Browser smoke tests also exercised responsive navigation, dashboard KPIs, book filters/pagination/modal, user create flow, fine controls, and settings tabs.

Changes made:

- Replaced a stale copyright year with the current year.
- Prevented malformed encoded login errors from crashing the page.
- Kept OAuth failure details actionable but generic, avoiding technical data in user-visible URLs.
- Retained existing focus styles, semantic headings, dialogs, labels, responsive sidebar, loading, empty, and error patterns.

## Flutter mobile

Widget/integration tests exercised login/signup validation, password recovery retry, book search empty state, book details, borrow availability/confirmation, borrowed summary, overdue/fine status, profile/sign-out, and responsive widget rendering. Static analysis found no overflow/type/lifecycle diagnostics, and the debug APK built successfully.

No emulator or physical device was attached, so gesture quality, keyboard behavior on real devices, system font scaling, screen-reader announcements, and golden screenshot comparison remain manual checks. iOS rendering was not available on this Linux host.

## Accessibility and remaining checks

- Admin tests use role/label-based selectors, providing evidence that primary controls have accessible names.
- Color/status semantics and focus indicators are defined consistently in the existing design system.
- Before release, manually run WCAG 2.2 AA contrast/focus checks, 200% zoom, screen-reader flows, and Flutter text scale 1.3–2.0 on representative devices.
