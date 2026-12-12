"""Centralised audit recording.

Two write paths exist on purpose:

``record_event(db, ...)``
    Adds the audit row to the caller's SQLAlchemy session *without*
    committing. The business change and its audit record are committed (or
    rolled back) together, so a successful operation always has an audit row
    and a rolled-back operation never leaves a misleading "success" record.

``record_independent_event(...)``
    Writes in its own short transaction. Used for failures (the business
    transaction was rolled back), for events that have no business
    transaction (logins, access denials, exports) and by the request
    middleware. Errors are logged and swallowed: auditing a failure must never
    turn a 4xx into a 500.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.monitoring_config import monitoring_settings
from app.core.redaction import redact, sanitize_text
from app.core.request_context import (
    RequestContext,
    get_request_context,
    mark_audit_recorded,
)
from app.models.monitoring import AuditLog, UserSession


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Actor:
    user_id: str | None
    role: str | None = None
    name: str | None = None


SYSTEM_ACTOR = Actor(user_id=None, role="system", name="System")


def identity_role(identity: Mapping[str, Any]) -> str:
    from app.api.dependencies.authorization import identity_is_admin
    from app.api.dependencies.identity import identity_member_matches

    if identity_is_admin(dict(identity)):
        return "admin"
    if identity_member_matches(dict(identity)):
        return "member"
    return "user"


def identity_display_name(identity: Mapping[str, Any]) -> str | None:
    given = str(identity.get("given_name") or "").strip()
    family = str(identity.get("family_name") or "").strip()
    name = " ".join(part for part in (given, family) if part) or str(
        identity.get("name") or identity.get("preferred_username") or identity.get("username") or ""
    ).strip()
    return sanitize_text(name, 120) or None


def bind_request_identity(identity: Mapping[str, Any] | None) -> None:
    """Attach the *verified* identity to the active request context."""

    context = get_request_context()
    if context is None or not identity:
        return
    subject = str(identity.get("sub") or "").strip()
    if not subject:
        return
    if context.user_id == subject and context.user_role:
        return
    context.user_id = sanitize_text(subject, 200)
    context.user_role = identity_role(identity)
    context.actor_name = identity_display_name(identity)


def actor_from_identity(identity: Mapping[str, Any]) -> Actor:
    return Actor(
        user_id=sanitize_text(identity.get("sub"), 200) or None,
        role=identity_role(identity),
        name=identity_display_name(identity),
    )


def _context_actor(context: RequestContext | None) -> Actor:
    if context is None:
        return SYSTEM_ACTOR
    return Actor(user_id=context.user_id, role=context.user_role, name=context.actor_name)


def _verified_session(db: Session, context: RequestContext | None, user_id: str | None):
    """Return the session row only if the claimed session belongs to the user.

    The ``X-Session-ID`` header is client-controlled; it is attached to an
    audit record only after verifying it against the authenticated user.
    """

    if context is None or not context.claimed_session_id or not user_id:
        return None
    try:
        return (
            db.query(UserSession.id, UserSession.platform, UserSession.app_source)
            .filter(
                UserSession.id == context.claimed_session_id,
                UserSession.user_id == user_id,
            )
            .first()
        )
    except Exception:  # pragma: no cover - defensive; never block auditing
        logger.warning("Could not verify audit session reference", exc_info=True)
        return None


def _local_display_name(db: Session, user_id: str | None) -> str | None:
    """Name from the local users table, for tokens without name claims
    (e.g. mobile App-Native Auth access tokens)."""

    if not user_id:
        return None
    try:
        from app.models.users import User

        with db.no_autoflush:
            row = db.execute(select(User.name, User.email).where(User.id == user_id)).first()
    except Exception:  # pragma: no cover - never block auditing on a lookup
        logger.debug("Could not resolve local display name", exc_info=True)
        return None
    if row is None:
        return None
    return sanitize_text(row.name or row.email or "", 120) or None


def build_audit_log(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: Any = None,
    subject_user_id: Any = None,
    description: str = "",
    previous_values: Mapping[str, Any] | None = None,
    new_values: Mapping[str, Any] | None = None,
    status: str = "success",
    failure_reason: str | None = None,
    metadata: Mapping[str, Any] | None = None,
    actor: Actor | None = None,
    session_id: str | None = None,
    source: str | None = None,
    platform: str | None = None,
) -> AuditLog:
    context = get_request_context()
    resolved_actor = actor or _context_actor(context)
    actor_name = resolved_actor.name or _local_display_name(db, resolved_actor.user_id)
    if actor_name and context is not None and context.user_id == resolved_actor.user_id:
        context.actor_name = context.actor_name or actor_name
    verified = None
    if session_id is None:
        verified = _verified_session(db, context, resolved_actor.user_id)
        session_id = verified.id if verified else None

    if context is None:
        resolved_source = source or "system"
        request_id = None
        ip_address = None
    else:
        resolved_source = source or (verified.app_source if verified else context.app_source)
        request_id = context.request_id
        ip_address = context.client_ip
    resolved_platform = platform or (verified.platform if verified else None)
    if resolved_platform is None and context is not None:
        resolved_platform = context.platform

    return AuditLog(
        user_id=resolved_actor.user_id,
        user_role=resolved_actor.role,
        actor_name=actor_name,
        action=str(action),
        resource_type=str(resource_type),
        resource_id=sanitize_text(resource_id, 200) if resource_id is not None else None,
        subject_user_id=(
            sanitize_text(subject_user_id, 200) if subject_user_id not in (None, "") else None
        ),
        description=sanitize_text(description, 500),
        previous_values=redact(dict(previous_values)) if previous_values else None,
        new_values=redact(dict(new_values)) if new_values else None,
        status="failure" if status == "failure" else "success",
        failure_reason=sanitize_text(failure_reason, 500) if failure_reason else None,
        request_id=request_id,
        source=resolved_source,
        platform=resolved_platform,
        session_id=session_id,
        ip_address=ip_address,
        metadata_json=redact(dict(metadata or {})),
    )


def record_event(db: Session, **kwargs: Any) -> AuditLog:
    """Stage an audit record in the caller's transaction (no commit)."""

    row = build_audit_log(db, **kwargs)
    db.add(row)
    return row


class _FailureRateLimiter:
    """Per-process ceiling for independently written audit rows.

    Protects the database from floods of denied/failed requests. Successful
    business events are never rate limited.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._window = time.monotonic()
        self._count = 0

    def allow(self) -> bool:
        limit = monitoring_settings().audit_failure_max_per_minute
        with self._lock:
            now = time.monotonic()
            if now - self._window >= 60:
                self._window = now
                self._count = 0
            if self._count >= limit:
                return False
            self._count += 1
            return True


_failure_limiter = _FailureRateLimiter()


def record_independent_event(*, rate_limited: bool = False, **kwargs: Any) -> bool:
    """Write an audit row in its own transaction. Returns True on success."""

    if rate_limited and not _failure_limiter.allow():
        logger.warning(
            "Audit failure event dropped by rate limit",
            extra={"event": "audit.rate_limited", "audit_action": str(kwargs.get("action"))},
        )
        return False
    from app.db import SessionLocal

    try:
        with SessionLocal() as session:
            session.add(build_audit_log(session, **kwargs))
            session.commit()
        if kwargs.get("status") == "failure":
            # The request middleware will not write a second, generic failure
            # record for this request.
            mark_audit_recorded()
        return True
    except Exception:
        logger.error(
            "Failed to persist audit event",
            exc_info=True,
            extra={"event": "audit.write_failed", "audit_action": str(kwargs.get("action"))},
        )
        return False
