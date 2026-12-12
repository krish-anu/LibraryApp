"""Audit, session-tracking and operational log persistence.

* ``audit_logs`` – append-only business audit trail. Rows deliberately have no
  foreign keys so history survives deletion of users, books and other
  resources. A PostgreSQL trigger rejects UPDATE/DELETE/TRUNCATE unless the
  controlled retention job enables ``libraryapp.audit_purge`` for its own
  transaction.
* ``user_sessions`` – one row per authenticated application session (device).
* ``system_log_events`` – WARNING+ operational log records, kept for a short,
  configurable retention period so administrators can review errors without
  shell access. Every request is *not* persisted here; request logs go to the
  structured stdout log stream.
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    DDL,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    TEXT,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


AUDIT_STATUSES = ("success", "failure")
SESSION_STATUSES = ("active", "logged_out", "expired")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('success', 'failure')", name="ck_audit_logs_status"
        ),
        Index("ix_audit_logs_occurred_at", text("occurred_at DESC")),
        Index("ix_audit_logs_user_occurred", "user_id", text("occurred_at DESC")),
        Index("ix_audit_logs_action_occurred", "action", text("occurred_at DESC")),
        Index("ix_audit_logs_resource", "resource_type", "resource_id"),
        Index("ix_audit_logs_status_occurred", "status", text("occurred_at DESC")),
        Index("ix_audit_logs_subject_occurred", "subject_user_id", text("occurred_at DESC")),
        Index("ix_audit_logs_session", "session_id"),
        Index("ix_audit_logs_request", "request_id"),
    )

    id: Mapped[str] = mapped_column(TEXT, primary_key=True, default=lambda: str(uuid4()))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    user_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    user_role: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    actor_name: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    action: Mapped[str] = mapped_column(TEXT, nullable=False)
    resource_type: Mapped[str] = mapped_column(TEXT, nullable=False)
    resource_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    # The member affected by the action when it differs from the actor
    # (e.g. an administrator returning a member's loan).
    subject_user_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    description: Mapped[str] = mapped_column(TEXT, nullable=False, default="")
    previous_values: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    new_values: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(TEXT, nullable=False, default="success")
    failure_reason: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    request_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    source: Mapped[str] = mapped_column(TEXT, nullable=False, default="api")
    platform: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    session_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'logged_out', 'expired')",
            name="ck_user_sessions_status",
        ),
        # Only one *active* row per (user, client session key): repeated
        # registrations and token refreshes reuse it, while a fresh login after
        # logout may reuse the key without colliding with history.
        Index(
            "uq_user_sessions_active_client",
            "user_id",
            "client_session_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_user_sessions_user_started", "user_id", text("started_at DESC")),
        Index("ix_user_sessions_status_last_seen", "status", text("last_seen_at DESC")),
        Index("ix_user_sessions_expires", "expires_at", postgresql_where=text("status = 'active'")),
        Index("ix_user_sessions_started", text("started_at DESC")),
    )

    id: Mapped[str] = mapped_column(TEXT, primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(TEXT, nullable=False)
    user_role: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    actor_name: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    client_session_id: Mapped[str] = mapped_column(TEXT, nullable=False)
    app_source: Mapped[str] = mapped_column(TEXT, nullable=False, default="api")
    platform: Mapped[str] = mapped_column(TEXT, nullable=False, default="unknown")
    device_name: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    device_model: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    os_version: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    app_version: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    status: Mapped[str] = mapped_column(TEXT, nullable=False, default="active")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_reason: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    heartbeat_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class SystemLogEvent(Base):
    __tablename__ = "system_log_events"
    __table_args__ = (
        Index("ix_system_log_events_occurred", text("occurred_at DESC")),
        Index("ix_system_log_events_level_occurred", "level", text("occurred_at DESC")),
        Index("ix_system_log_events_request", "request_id"),
    )

    id: Mapped[str] = mapped_column(TEXT, primary_key=True, default=lambda: str(uuid4()))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    level: Mapped[str] = mapped_column(TEXT, nullable=False)
    logger: Mapped[str] = mapped_column(TEXT, nullable=False)
    message: Mapped[str] = mapped_column(TEXT, nullable=False)
    event: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    request_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    user_id: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    method: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    path: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exception_type: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    instance: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )


# --------------------------------------------------------------------------- #
# Database-level immutability for audit_logs.
# The same SQL is used by scripts/migrations so both paths stay identical.
# --------------------------------------------------------------------------- #
AUDIT_PURGE_SETTING = "libraryapp.audit_purge"

AUDIT_APPEND_ONLY_FUNCTION_SQL = f"""
CREATE OR REPLACE FUNCTION audit_logs_prevent_mutation() RETURNS trigger AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE')
       AND current_setting('{AUDIT_PURGE_SETTING}', true) = 'on' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NULL;
    END IF;
    RAISE EXCEPTION USING
        MESSAGE = 'audit_logs is append-only (' || TG_OP || ' rejected)',
        ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql
"""

AUDIT_APPEND_ONLY_TRIGGER_SQL = (
    "CREATE OR REPLACE TRIGGER audit_logs_append_only "
    "BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION audit_logs_prevent_mutation()"
)

AUDIT_NO_TRUNCATE_TRIGGER_SQL = (
    "CREATE OR REPLACE TRIGGER audit_logs_no_truncate "
    "BEFORE TRUNCATE ON audit_logs "
    "FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_prevent_mutation()"
)

for _statement in (
    AUDIT_APPEND_ONLY_FUNCTION_SQL,
    AUDIT_APPEND_ONLY_TRIGGER_SQL,
    AUDIT_NO_TRUNCATE_TRIGGER_SQL,
):
    event.listen(
        AuditLog.__table__,
        "after_create",
        # DDL applies %-style formatting, so literal percent signs are escaped.
        DDL(_statement.replace("%", "%%")).execute_if(dialect="postgresql"),
    )


@event.listens_for(AuditLog, "before_update")
def _reject_audit_update(_mapper, _connection, _target) -> None:
    raise PermissionError("Audit records are append-only and cannot be modified")


@event.listens_for(AuditLog, "before_delete")
def _reject_audit_delete(_mapper, _connection, _target) -> None:
    raise PermissionError("Audit records are append-only and cannot be deleted")
