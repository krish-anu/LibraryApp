import { NextRequest, NextResponse } from "next/server";
import { verifyAdmin } from "@/lib/auth/verify-admin";
import { APP_SESSION_COOKIE, libraryApiUrl } from "@/lib/server-api";

/**
 * Administrator application-session tracking.
 *
 * The backend derives the user from the access token; the dashboard only
 * supplies a random client session key and descriptive device data. The
 * server-issued session ID is kept in an httpOnly cookie so browser code never
 * handles it directly.
 */

type SessionResponse = {
  session: { id: string; status: string; presence: string };
  created: boolean;
  heartbeat_interval_seconds: number;
};

const SAFE_ID = /^[A-Za-z0-9-]{8,64}$/;

export function describeBrowser(userAgent: string | null) {
  const ua = userAgent || "";
  const browser = /Edg\//.test(ua)
    ? "Edge"
    : /Chrome\//.test(ua)
      ? "Chrome"
      : /Firefox\//.test(ua)
        ? "Firefox"
        : /Safari\//.test(ua)
          ? "Safari"
          : "Browser";
  const os = /Windows/.test(ua)
    ? "Windows"
    : /Mac OS X/.test(ua)
      ? "macOS"
      : /Android/.test(ua)
        ? "Android"
        : /(iPhone|iPad)/.test(ua)
          ? "iOS"
          : /Linux/.test(ua)
            ? "Linux"
            : "Unknown OS";
  return { device_name: `${browser} on ${os}`, os_version: os };
}

export function appSessionCookieOptions(maxAge: number) {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge,
    sameSite: "lax" as const,
  };
}

async function sessionCall<T>(
  accessToken: string,
  path: string,
  init: RequestInit = {},
): Promise<{ status: number; body: T | null }> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${accessToken}`);
  headers.set("X-Client-App", "admin");
  headers.set("X-Client-Platform", "web");
  if (init.body) headers.set("Content-Type", "application/json");
  const response = await fetch(libraryApiUrl(path), {
    ...init,
    headers,
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  const body = (await response.json().catch(() => null)) as T | null;
  return { status: response.status, body };
}

/** Register a session after sign-in. Best effort: never blocks login. */
export async function registerAdminSession(
  accessToken: string,
  userAgent: string | null,
  reason: "login" | "restore" = "login",
): Promise<string | null> {
  try {
    const { status, body } = await sessionCall<SessionResponse>(
      accessToken,
      "/sessions",
      {
        method: "POST",
        body: JSON.stringify({
          client_session_id: crypto.randomUUID(),
          platform: "web",
          app_source: "admin",
          reason,
          ...describeBrowser(userAgent),
        }),
      },
    );
    return status === 200 && body?.session?.id ? body.session.id : null;
  } catch (error) {
    console.error("[SESSION] Failed to register admin session", error);
    return null;
  }
}

/** Record an explicit logout for this browser's session only. */
export async function endAdminSession(accessToken: string, sessionId: string) {
  if (!SAFE_ID.test(sessionId)) return;
  try {
    await sessionCall(accessToken, `/sessions/${sessionId}/logout`, {
      method: "POST",
    });
  } catch (error) {
    console.error("[SESSION] Failed to record admin logout", error);
  }
}

/**
 * POST /api/monitoring/heartbeat – called by the dashboard while the tab is
 * visible. Re-registers transparently when the previous session ended.
 */
export async function POST(request: NextRequest) {
  const auth = await verifyAdmin(request);
  if (auth.error) return auth.error;

  const accessToken = request.cookies.get("library_session")?.value || "";
  const sessionId = request.cookies.get(APP_SESSION_COOKIE)?.value || "";
  const maxAge = 60 * 60 * 12;

  try {
    if (SAFE_ID.test(sessionId)) {
      const { status, body } = await sessionCall<{
        presence: string;
        next_heartbeat_seconds: number;
      }>(accessToken, `/sessions/${sessionId}/heartbeat`, { method: "POST" });
      if (status === 200 && body) {
        return NextResponse.json({
          ok: true,
          presence: body.presence,
          nextHeartbeatSeconds: body.next_heartbeat_seconds,
        });
      }
      if (status !== 404 && status !== 410) {
        return NextResponse.json({ ok: false }, { status: 502 });
      }
    }

    // No session yet (signed in before tracking existed) or it ended after
    // the idle timeout: the administrator did not just sign in, so this is
    // recorded as a restored session rather than a new login.
    const newId = await registerAdminSession(
      accessToken,
      request.headers.get("user-agent"),
      "restore",
    );
    if (!newId) {
      return NextResponse.json({ ok: false }, { status: 502 });
    }
    const response = NextResponse.json({ ok: true, presence: "online", nextHeartbeatSeconds: 60 });
    response.cookies.set(APP_SESSION_COOKIE, newId, appSessionCookieOptions(maxAge));
    return response;
  } catch (error) {
    console.error("[SESSION] Heartbeat failed", error);
    return NextResponse.json({ ok: false }, { status: 502 });
  }
}
