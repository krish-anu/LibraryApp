import { NextRequest, NextResponse } from "next/server";
import { verifyAdmin } from "@/lib/auth/verify-admin";
import {
  handleLibraryApiError,
  libraryApi,
  libraryApiRaw,
} from "@/lib/server-api";

/**
 * Server-side BFF for the Monitoring & Audit section. Only allowlisted query
 * parameters are forwarded, and only to fixed backend paths, so the browser
 * cannot use these routes as an open proxy. Authorization is enforced twice:
 * here (administrator session) and by the API (admin role + audit scope).
 */

const AUDIT_PARAMS = [
  "page",
  "limit",
  "sort",
  "order",
  "user_id",
  "user_role",
  "action",
  "resource_type",
  "resource_id",
  "status",
  "source",
  "platform",
  "session_id",
  "request_id",
  "date_from",
  "date_to",
  "search",
];
const SESSION_PARAMS = [
  "page",
  "limit",
  "sort",
  "order",
  "user_id",
  "status",
  "presence",
  "platform",
  "source",
  "user_role",
  "date_from",
  "date_to",
  "search",
];
const SYSTEM_LOG_PARAMS = [
  "page",
  "limit",
  "order",
  "level",
  "logger",
  "event",
  "request_id",
  "date_from",
  "date_to",
  "search",
];
const SAFE_SEGMENT = /^[A-Za-z0-9._:@-]{1,200}$/;

function forwardQuery(request: NextRequest, allowed: string[]) {
  const params = new URLSearchParams();
  for (const key of allowed) {
    for (const value of request.nextUrl.searchParams.getAll(key)) {
      if (value !== "") params.append(key, value.slice(0, 200));
    }
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

async function proxyJson(
  request: NextRequest,
  path: string,
  context: string,
) {
  const auth = await verifyAdmin(request);
  if (auth.error) return auth.error;
  try {
    return NextResponse.json(await libraryApi(request, path), {
      headers: { "Cache-Control": "no-store" },
    });
  } catch (error) {
    return handleLibraryApiError(context, error);
  }
}

function invalidSegment() {
  return NextResponse.json({ error: "Invalid identifier" }, { status: 400 });
}

export function getOverview(request: NextRequest) {
  return proxyJson(
    request,
    `/monitoring/overview${forwardQuery(request, ["tz_offset_minutes", "trend_days"])}`,
    "Error fetching monitoring overview:",
  );
}

export function getAuditLogs(request: NextRequest) {
  return proxyJson(
    request,
    `/monitoring/audit-logs${forwardQuery(request, AUDIT_PARAMS)}`,
    "Error fetching audit logs:",
  );
}

export function getAuditLog(request: NextRequest, id: string) {
  if (!SAFE_SEGMENT.test(id)) return invalidSegment();
  return proxyJson(
    request,
    `/monitoring/audit-logs/${encodeURIComponent(id)}`,
    "Error fetching audit record:",
  );
}

export function getLoginHistory(request: NextRequest) {
  return proxyJson(
    request,
    `/monitoring/login-history${forwardQuery(request, AUDIT_PARAMS)}`,
    "Error fetching login history:",
  );
}

export function getUserActivity(request: NextRequest, userId: string) {
  if (!SAFE_SEGMENT.test(userId)) return invalidSegment();
  return proxyJson(
    request,
    `/monitoring/users/${encodeURIComponent(userId)}/activity${forwardQuery(
      request,
      AUDIT_PARAMS.filter((key) => key !== "user_id"),
    )}`,
    "Error fetching user activity:",
  );
}

export function getActiveUsers(request: NextRequest) {
  return proxyJson(
    request,
    `/monitoring/active-users${forwardQuery(request, SESSION_PARAMS)}`,
    "Error fetching active users:",
  );
}

export function getSessions(request: NextRequest) {
  return proxyJson(
    request,
    `/monitoring/sessions${forwardQuery(request, SESSION_PARAMS)}`,
    "Error fetching sessions:",
  );
}

export function getSystemLogs(request: NextRequest) {
  return proxyJson(
    request,
    `/monitoring/system-logs${forwardQuery(request, SYSTEM_LOG_PARAMS)}`,
    "Error fetching system logs:",
  );
}

export function getEventTypes(request: NextRequest) {
  return proxyJson(request, "/monitoring/events", "Error fetching event types:");
}

export function getMonitoringConfig(request: NextRequest) {
  return proxyJson(request, "/monitoring/config", "Error fetching monitoring config:");
}

export async function exportAuditCsv(request: NextRequest) {
  const auth = await verifyAdmin(request);
  if (auth.error) return auth.error;
  try {
    const upstream = await libraryApiRaw(
      request,
      `/monitoring/audit-logs/export${forwardQuery(
        request,
        AUDIT_PARAMS.filter((key) => !["page", "limit", "sort", "order"].includes(key)),
      )}`,
    );
    if (!upstream.ok || !upstream.body) {
      const body = await upstream.json().catch(() => ({}));
      return NextResponse.json(
        { error: (body as { detail?: string }).detail || "Export failed" },
        { status: upstream.status || 502 },
      );
    }
    return new NextResponse(upstream.body, {
      status: 200,
      headers: {
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition":
          upstream.headers.get("content-disposition") ||
          'attachment; filename="audit-report.csv"',
        "Cache-Control": "no-store",
      },
    });
  } catch (error) {
    return handleLibraryApiError("Error exporting audit logs:", error);
  }
}
