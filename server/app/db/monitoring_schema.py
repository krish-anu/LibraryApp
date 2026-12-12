"""Idempotent DDL for audit logging, session tracking and system log storage.

Applied at application start-up (``app.core.lifespan``) and by
``scripts/migrations/migrate_startup_schema.py``. Every statement can be run
repeatedly. Nothing here drops or truncates data.
"""

from app.models.monitoring import (
    AUDIT_APPEND_ONLY_FUNCTION_SQL,
    AUDIT_APPEND_ONLY_TRIGGER_SQL,
    AUDIT_NO_TRUNCATE_TRIGGER_SQL,
)


MONITORING_MIGRATION_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
        id TEXT PRIMARY KEY,
        occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        user_id TEXT,
        user_role TEXT,
        actor_name TEXT,
        action TEXT NOT NULL,
        resource_type TEXT NOT NULL,
        resource_id TEXT,
        subject_user_id TEXT,
        description TEXT NOT NULL DEFAULT '',
        previous_values JSONB,
        new_values JSONB,
        status TEXT NOT NULL DEFAULT 'success',
        failure_reason TEXT,
        request_id TEXT,
        source TEXT NOT NULL DEFAULT 'api',
        platform TEXT,
        session_id TEXT,
        ip_address TEXT,
        metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
        CONSTRAINT ck_audit_logs_status CHECK (status IN ('success', 'failure'))
    )
    """,
    "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS subject_user_id TEXT",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_occurred_at ON audit_logs (occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_user_occurred ON audit_logs (user_id, occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_action_occurred ON audit_logs (action, occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_resource ON audit_logs (resource_type, resource_id)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_status_occurred ON audit_logs (status, occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_subject_occurred ON audit_logs (subject_user_id, occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_session ON audit_logs (session_id)",
    "CREATE INDEX IF NOT EXISTS ix_audit_logs_request ON audit_logs (request_id)",
    AUDIT_APPEND_ONLY_FUNCTION_SQL,
    AUDIT_APPEND_ONLY_TRIGGER_SQL,
    AUDIT_NO_TRUNCATE_TRIGGER_SQL,
    """
    CREATE TABLE IF NOT EXISTS user_sessions (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        user_role TEXT,
        actor_name TEXT,
        client_session_id TEXT NOT NULL,
        app_source TEXT NOT NULL DEFAULT 'api',
        platform TEXT NOT NULL DEFAULT 'unknown',
        device_name TEXT,
        device_model TEXT,
        os_version TEXT,
        app_version TEXT,
        user_agent TEXT,
        ip_address TEXT,
        status TEXT NOT NULL DEFAULT 'active',
        started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        expires_at TIMESTAMPTZ NOT NULL,
        ended_at TIMESTAMPTZ,
        end_reason TEXT,
        heartbeat_count INTEGER NOT NULL DEFAULT 0,
        CONSTRAINT ck_user_sessions_status CHECK (status IN ('active', 'logged_out', 'expired'))
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_sessions_active_client "
    "ON user_sessions (user_id, client_session_id) WHERE status = 'active'",
    "CREATE INDEX IF NOT EXISTS ix_user_sessions_user_started ON user_sessions (user_id, started_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_user_sessions_status_last_seen ON user_sessions (status, last_seen_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_user_sessions_expires ON user_sessions (expires_at) WHERE status = 'active'",
    "CREATE INDEX IF NOT EXISTS ix_user_sessions_started ON user_sessions (started_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS system_log_events (
        id TEXT PRIMARY KEY,
        occurred_at TIMESTAMPTZ NOT NULL,
        level TEXT NOT NULL,
        logger TEXT NOT NULL,
        message TEXT NOT NULL,
        event TEXT,
        request_id TEXT,
        user_id TEXT,
        method TEXT,
        path TEXT,
        status_code INTEGER,
        exception_type TEXT,
        instance TEXT,
        metadata JSONB NOT NULL DEFAULT '{}'::jsonb
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_system_log_events_occurred ON system_log_events (occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_system_log_events_level_occurred ON system_log_events (level, occurred_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_system_log_events_request ON system_log_events (request_id)",
]
