import type { Route } from "@playwright/test";
import { expect, mockAdminApis, test } from "../admin-fixture";

const json = (body: unknown, status = 200) => async (route: Route) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

const now = new Date().toISOString();

const auditEntry = {
  id: "audit-1",
  occurred_at: now,
  user_id: "admin-1",
  user_role: "admin",
  actor_name: "Desk Admin",
  action: "book.updated",
  resource_type: "book",
  resource_id: "book-1",
  subject_user_id: null,
  description: "Updated book 'Clean Code'",
  status: "success",
  failure_reason: null,
  source: "admin",
  platform: "web",
  session_id: null,
  request_id: "req-12345678",
  has_changes: true,
};

const session = {
  id: "s1",
  user_id: "member-1",
  user_name: "Mobile Member",
  user_email: "member@example.com",
  user_role: "member",
  app_source: "mobile",
  platform: "android",
  device_name: "Pixel 8",
  device_model: null,
  os_version: "Android 15",
  app_version: "1.0.0",
  status: "active",
  presence: "online",
  started_at: now,
  last_seen_at: now,
  ended_at: null,
  end_reason: null,
  duration_seconds: 600,
};

const overview = {
  online_users: 3,
  away_users: 1,
  active_sessions: 5,
  signed_in_users: 4,
  sessions_by_platform: { android: 3, web: 2 },
  today: {
    logins: 7,
    failed_logins: 1,
    business_activities: 12,
    reservations: 2,
    loans: 4,
    returns: 1,
    failures: 1,
    access_denied: 0,
    system_errors: 0,
  },
  recent_admin_activity: [auditEntry],
  recent_system_errors: [],
  trend: [{ date: "2026-12-12", logins: 7, loans: 4, reservations: 2, failures: 1 }],
};

test.describe("monitoring & audit dashboard", () => {
  test("overview shows real-time counters and recent admin activity", async ({ adminPage: page }) => {
    await mockAdminApis(page, { "/api/monitoring/overview": json(overview) });
    await page.goto("/monitoring");
    await expect(page.getByRole("heading", { name: "Monitoring & Audit" })).toBeVisible();
    await expect(page.getByText("Online now")).toBeVisible();
    await expect(page.locator(":visible", { hasText: /^Updated book 'Clean Code'$/ }).first()).toBeVisible();
  });

  test("activity logs list entries and forward filters to the API", async ({ adminPage: page }) => {
    const requested: string[] = [];
    await mockAdminApis(page, {
      "/api/monitoring/events": json({ data: [{ action: "book.updated", description: "Book updated" }] }),
      "/api/monitoring/audit-logs": async (route) => {
        requested.push(route.request().url());
        await json({ data: [auditEntry], totalCount: 1 })(route);
      },
    });
    await page.goto("/monitoring/activity");
    await expect(page.locator(":visible", { hasText: /^Updated book 'Clean Code'$/ }).first()).toBeVisible();
    await page.getByLabel("Search activity").fill("Clean");
    await expect.poll(() => requested.some((url) => url.includes("search=Clean"))).toBe(true);
  });

  test("active users show presence and device information", async ({ adminPage: page }) => {
    await mockAdminApis(page, {
      "/api/monitoring/active-users": json({ data: [session], totalCount: 1 }),
    });
    await page.goto("/monitoring/active-users");
    await expect(page.locator("p:visible", { hasText: "Mobile Member" }).first()).toBeVisible();
    await expect(page.locator(":visible", { hasText: /^online$/i }).first()).toBeVisible();
  });

  test("permission errors are surfaced instead of empty data", async ({ adminPage: page }) => {
    await mockAdminApis(page, {
      "/api/monitoring/system-logs": json({ detail: "Forbidden" }, 403),
    });
    await page.goto("/monitoring/system-logs");
    await expect(page.getByRole("alert")).toBeVisible();
  });
});
