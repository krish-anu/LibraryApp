"""Request correlation, structured request logging and failure auditing.

Implemented as a pure ASGI middleware (no ``BaseHTTPMiddleware``) so it adds
negligible overhead and does not interfere with streaming responses.

Per request it:

1. Accepts a well-formed ``X-Request-ID`` or generates one, binds it to the
   request context and echoes it in the response.
2. Emits one structured ``http.request`` log line (method, normalised route
   template, status, duration, user ID) – never headers or bodies.
3. Records audit events for operations that did not succeed:
   * ``security.access_denied`` for authenticated 403 responses;
   * a ``failure`` record for the business operation the endpoint declared via
     :func:`app.core.request_context.declare_audit_intent`.
   These are written in an independent transaction because the business
   transaction has been rolled back.
4. Converts unexpected exceptions into a generic 500 JSON body containing only
   the correlation ID; the stack trace goes to the secured log stream.
"""

from __future__ import annotations

import contextvars
import logging
import os
import time

import anyio
from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.datastructures import Headers, MutableHeaders

from .redaction import sanitize_text
from .request_context import (
    CLIENT_APP_HEADER,
    CLIENT_PLATFORM_HEADER,
    REQUEST_ID_HEADER,
    SESSION_ID_HEADER,
    RequestContext,
    normalize_app_source,
    normalize_platform,
    normalize_request_id,
    normalize_session_id,
    reset_request_context,
    set_request_context,
)
from .security import client_identifier


logger = logging.getLogger("app.http")


def _excluded_paths() -> set[str]:
    raw = os.getenv("REQUEST_LOG_EXCLUDE_PATHS", "/favicon.ico")
    return {part.strip() for part in raw.split(",") if part.strip()}


def _status_level(status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status in (401, 403):
        return logging.WARNING
    return logging.INFO


def _record_failure_audits(context: RequestContext, status: int) -> None:
    from app.services.audit import AuditAction, ResourceType, record_independent_event

    intent = context.audit_intent
    if context.audit_recorded:
        # The endpoint already wrote a specific failure record.
        return
    if status == 403 and context.user_id:
        record_independent_event(
            rate_limited=True,
            action=AuditAction.ACCESS_DENIED,
            resource_type=intent.resource_type if intent else ResourceType.API,
            resource_id=intent.resource_id if intent else None,
            description=f"Access denied to {context.method} {context.route or context.path}",
            status="failure",
            failure_reason=context.failure_reason or "Forbidden",
            metadata={
                "method": context.method,
                "route": context.route or context.path,
                "attempted_action": intent.action if intent else None,
            },
        )
        return

    if intent is None or not context.user_id:
        return
    record_independent_event(
        rate_limited=True,
        action=intent.action,
        resource_type=intent.resource_type,
        resource_id=intent.resource_id,
        subject_user_id=intent.subject_user_id,
        description=intent.description or f"Failed: {intent.action}",
        status="failure",
        failure_reason=context.failure_reason or f"HTTP {status}",
        metadata={"http_status": status, "route": context.route or context.path},
    )


class RequestContextMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request = Request(scope)
        context = RequestContext(
            request_id=normalize_request_id(headers.get(REQUEST_ID_HEADER)),
            method=scope.get("method", ""),
            path=sanitize_text(scope.get("path", ""), 300),
            client_ip=sanitize_text(client_identifier(request), 64),
            user_agent=sanitize_text(headers.get("user-agent"), 300) or None,
            app_source=normalize_app_source(headers.get(CLIENT_APP_HEADER)),
            platform=normalize_platform(headers.get(CLIENT_PLATFORM_HEADER)),
            claimed_session_id=normalize_session_id(headers.get(SESSION_ID_HEADER)),
        )
        token = set_request_context(context)
        started = time.perf_counter()
        response_started = False
        status_code = 500

        async def send_with_request_id(message):
            nonlocal response_started, status_code
            if message["type"] == "http.response.start":
                response_started = True
                status_code = int(message["status"])
                MutableHeaders(scope=message)["X-Request-ID"] = context.request_id
            await send(message)

        unhandled: BaseException | None = None
        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as exc:  # noqa: BLE001 - converted to a safe 500
            unhandled = exc
            status_code = 500
            if not response_started:
                response = JSONResponse(
                    status_code=500,
                    content={
                        "detail": "Internal server error",
                        "request_id": context.request_id,
                    },
                    headers={"X-Request-ID": context.request_id},
                )
                await response(scope, receive, send)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            route = scope.get("route")
            context.route = getattr(route, "path", None)
            try:
                await self._finalize(context, status_code, duration_ms, unhandled)
            finally:
                reset_request_context(token)

    async def _finalize(
        self,
        context: RequestContext,
        status_code: int,
        duration_ms: float,
        unhandled: BaseException | None,
    ) -> None:
        if unhandled is not None:
            category = "database" if isinstance(unhandled, SQLAlchemyError) else "unexpected"
            context.failure_reason = context.failure_reason or "Internal server error"
            logger.error(
                "Unhandled exception while processing request",
                exc_info=(type(unhandled), unhandled, unhandled.__traceback__),
                extra={
                    "event": "http.unhandled_exception",
                    "error_category": category,
                    "method": context.method,
                    "route": context.route or context.path,
                    "status_code": 500,
                },
            )

        if context.path not in _excluded_paths():
            logger.log(
                _status_level(status_code),
                "%s %s -> %s (%.2f ms)",
                context.method,
                context.route or context.path,
                status_code,
                duration_ms,
                extra={
                    "event": "http.request",
                    "method": context.method,
                    "route": context.route or context.path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                    "client_ip": context.client_ip,
                    "app_source": context.app_source,
                    "user_role": context.user_role,
                    # Request logs at INFO/401 level stay in stdout only;
                    # the dedicated warnings below reach system_log_events.
                    "skip_db_log": status_code < 500 or unhandled is not None,
                },
            )
        if status_code == 401:
            logger.warning(
                "Authentication failed",
                extra={
                    "event": "security.unauthenticated",
                    "method": context.method,
                    "route": context.route or context.path,
                    "status_code": 401,
                    "reason": context.failure_reason,
                },
            )
        elif status_code == 403:
            logger.warning(
                "Authorization denied",
                extra={
                    "event": "security.forbidden",
                    "method": context.method,
                    "route": context.route or context.path,
                    "status_code": 403,
                    "reason": context.failure_reason,
                },
            )

        if status_code >= 400:
            try:
                # Run the blocking DB write off the event loop, with this
                # request's context so the audit row carries its identifiers.
                snapshot = contextvars.copy_context()
                await anyio.to_thread.run_sync(
                    snapshot.run, _record_failure_audits, context, status_code
                )
            except Exception:  # pragma: no cover - auditing never breaks a response
                logger.error("Failure audit recording raised", exc_info=True)
