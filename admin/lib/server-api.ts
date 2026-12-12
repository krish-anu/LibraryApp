import { NextRequest, NextResponse } from "next/server";

export class LibraryApiError extends Error {
  status: number;
  details: unknown;

  constructor(message: string, status: number, details: unknown) {
    super(message);
    this.name = "LibraryApiError";
    this.status = status;
    this.details = details;
  }
}

export function apiBaseUrl() {
  const url = (
    process.env.LIBRARY_API_BASE_URL ||
    process.env.SERVER_API_URL ||
    "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");
  if (
    process.env.NODE_ENV === "production" &&
    url.startsWith("http://") &&
    !url.startsWith("http://127.0.0.1") &&
    !url.startsWith("http://localhost")
  ) {
    throw new Error("LIBRARY_API_BASE_URL must use HTTPS in production.");
  }
  return url;
}

export const APP_SESSION_COOKIE = "library_app_session";
const SAFE_ID = /^[A-Za-z0-9._:-]{8,64}$/;

/**
 * Headers that let the backend correlate requests and attribute audit records
 * to the dashboard and to the administrator's verified application session.
 * The backend still verifies the session belongs to the token's user.
 */
export function monitoringHeaders(request: NextRequest, headers: Headers) {
  headers.set("X-Client-App", "admin");
  headers.set("X-Client-Platform", "web");
  const inbound = request.headers.get("x-request-id") || "";
  headers.set(
    "X-Request-ID",
    SAFE_ID.test(inbound) ? inbound : crypto.randomUUID().replaceAll("-", ""),
  );
  const sessionId = request.cookies.get(APP_SESSION_COOKIE)?.value || "";
  if (SAFE_ID.test(sessionId)) {
    headers.set("X-Session-ID", sessionId);
  }
}

export function libraryApiUrl(path: string) {
  return `${apiBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
}

async function readResponseBody(response: Response) {
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return response.json().catch(() => null);
  }
  return response.text().catch(() => "");
}

function formatApiDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;

  if (Array.isArray(detail)) {
    const messages = detail
      .map((entry) => {
        if (typeof entry === "string") return entry;
        if (!entry || typeof entry !== "object") return null;

        const issue = entry as { loc?: unknown; msg?: unknown };
        const location = Array.isArray(issue.loc)
          ? issue.loc.filter((part) => part !== "body").join(".")
          : "";
        const message = typeof issue.msg === "string" ? issue.msg : "";

        if (location && message) return `${location}: ${message}`;
        return message || null;
      })
      .filter(Boolean);

    return messages.length > 0 ? messages.join("; ") : null;
  }

  if (detail && typeof detail === "object") {
    return JSON.stringify(detail);
  }

  return null;
}

export async function libraryApi<T>(
  request: NextRequest,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  const accessToken = request.cookies.get("library_session")?.value;

  if (accessToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  monitoringHeaders(request, headers);

  const response = await fetch(libraryApiUrl(path), {
    ...init,
    headers,
    cache: "no-store",
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const body = await readResponseBody(response);

  if (!response.ok) {
    const detail =
      typeof body === "object" && body && "detail" in body
        ? (body as { detail?: unknown }).detail
        : null;
    const message =
      formatApiDetail(detail) ||
      `Library API request failed with status ${response.status}`;
    throw new LibraryApiError(message, response.status, body);
  }

  return body as T;
}

/** Authenticated passthrough that returns the raw backend response (e.g. CSV). */
export async function libraryApiRaw(
  request: NextRequest,
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const headers = new Headers(init.headers);
  const accessToken = request.cookies.get("library_session")?.value;
  if (accessToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  monitoringHeaders(request, headers);
  return fetch(libraryApiUrl(path), { ...init, headers, cache: "no-store" });
}

export function handleLibraryApiError(context: string, error: unknown) {
  console.error(context, error);

  if (error instanceof LibraryApiError) {
    return NextResponse.json(
      {
        error: error.message,
        details: error.details,
      },
      { status: error.status },
    );
  }

  return NextResponse.json(
    { error: "Unable to reach the library API" },
    { status: 502 },
  );
}
