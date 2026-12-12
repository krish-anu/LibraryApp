"""Per-request context shared by logging, auditing and session tracking.

A single mutable :class:`RequestContext` object is stored in a ``ContextVar``
for the lifetime of one HTTP request. Code that runs in the request task or in
a worker thread (sync FastAPI endpoints run through ``anyio`` which copies the
context) sees the *same object*, so values bound late in the request (such as
the verified identity) are visible to the middleware when the response is
logged.
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


REQUEST_ID_HEADER = "x-request-id"
SESSION_ID_HEADER = "x-session-id"
CLIENT_APP_HEADER = "x-client-app"
CLIENT_PLATFORM_HEADER = "x-client-platform"

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,64}$")

# Application sources an audit record can be attributed to. Values outside this
# allowlist are reported as "api" so client-controlled headers cannot inject
# arbitrary labels into audit reports.
APP_SOURCES = {"mobile", "admin", "api", "system"}
PLATFORMS = {"android", "ios", "web", "macos", "windows", "linux", "unknown"}


@dataclass
class AuditIntent:
    """The business operation a request is attempting.

    Declared by endpoints so that the request middleware can record a failure
    audit event when the operation does not succeed.
    """

    action: str
    resource_type: str
    resource_id: str | None = None
    description: str | None = None
    subject_user_id: str | None = None


@dataclass
class RequestContext:
    request_id: str
    method: str = ""
    path: str = ""
    route: str | None = None
    client_ip: str | None = None
    user_agent: str | None = None
    app_source: str = "api"
    platform: str | None = None
    claimed_session_id: str | None = None
    user_id: str | None = None
    user_role: str | None = None
    actor_name: str | None = None
    audit_intent: AuditIntent | None = None
    audit_recorded: bool = False
    failure_reason: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


_current: ContextVar[RequestContext | None] = ContextVar(
    "libraryapp_request_context", default=None
)


def new_request_id() -> str:
    return uuid.uuid4().hex


def normalize_request_id(raw: str | None) -> str:
    """Accept a well-formed inbound correlation ID or generate a new one."""

    value = (raw or "").strip()
    if value and _REQUEST_ID_PATTERN.fullmatch(value):
        return value
    return new_request_id()


def normalize_session_id(raw: str | None) -> str | None:
    value = (raw or "").strip()
    if value and _SESSION_ID_PATTERN.fullmatch(value):
        return value
    return None


def normalize_app_source(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    return value if value in APP_SOURCES - {"system"} else "api"


def normalize_platform(raw: str | None) -> str | None:
    value = (raw or "").strip().lower()
    if not value:
        return None
    return value if value in PLATFORMS else "unknown"


def get_request_context() -> RequestContext | None:
    return _current.get()


def set_request_context(context: RequestContext | None):
    return _current.set(context)


def reset_request_context(token) -> None:
    _current.reset(token)


def current_request_id() -> str | None:
    context = _current.get()
    return context.request_id if context else None


def declare_audit_intent(
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    description: str | None = None,
    subject_user_id: str | None = None,
) -> None:
    """Declare the operation this request performs (used for failure audits)."""

    context = _current.get()
    if context is not None:
        context.audit_intent = AuditIntent(
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            description=description,
            subject_user_id=subject_user_id,
        )


def mark_audit_recorded() -> None:
    context = _current.get()
    if context is not None:
        context.audit_recorded = True
