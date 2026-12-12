"""Monitoring migrations, retention clean-up and the system-log writer."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import inspect, text

from app.db.monitoring_schema import MONITORING_MIGRATION_STATEMENTS
from app.models.monitoring import AuditLog, SystemLogEvent, UserSession
from app.services.audit import AuditAction, ResourceType, record_event
from app.services.monitoring.maintenance import purge_expired_records, run_maintenance
from scripts.migrations.migrate_startup_schema import MIGRATION_STATEMENTS


def test_monitoring_statements_are_part_of_the_startup_migration():
    for statement in MONITORING_MIGRATION_STATEMENTS:
        assert statement in MIGRATION_STATEMENTS
    normalized = [" ".join(s.upper().split()) for s in MONITORING_MIGRATION_STATEMENTS]
    assert not [s for s in normalized if s.startswith(("DROP ", "TRUNCATE ", "DELETE "))]


def test_monitoring_migration_is_idempotent_on_fresh_schema(db_session):
    bind = db_session.get_bind()
    db_session.close()
    for table in (AuditLog.__table__, UserSession.__table__, SystemLogEvent.__table__):
        table.drop(bind, checkfirst=True)

    with bind.begin() as conn:
        for _ in range(2):
            for statement in MONITORING_MIGRATION_STATEMENTS:
                conn.exec_driver_sql(statement)

    inspector = inspect(bind)
    assert {"audit_logs", "user_sessions", "system_log_events"} <= set(inspector.get_table_names())
    audit_indexes = {index["name"] for index in inspector.get_indexes("audit_logs")}
    assert {
        "ix_audit_logs_occurred_at",
        "ix_audit_logs_user_occurred",
        "ix_audit_logs_action_occurred",
        "ix_audit_logs_resource",
        "ix_audit_logs_subject_occurred",
    } <= audit_indexes
    session_indexes = {index["name"] for index in inspector.get_indexes("user_sessions")}
    assert {"uq_user_sessions_active_client", "ix_user_sessions_status_last_seen"} <= session_indexes
    with bind.connect() as conn:
        triggers = {
            row[0]
            for row in conn.execute(
                text("SELECT tgname FROM pg_trigger WHERE tgrelid = 'audit_logs'::regclass")
            )
        }
    assert {"audit_logs_append_only", "audit_logs_no_truncate"} <= triggers
    # Columns created by raw SQL match the ORM model.
    columns = {column["name"] for column in inspector.get_columns("audit_logs")}
    assert columns == {column.name for column in AuditLog.__table__.columns}


def test_retention_purges_only_old_records(db_session, monkeypatch):
    monkeypatch.setenv("AUDIT_RETENTION_DAYS", "30")
    monkeypatch.setenv("SESSION_RETENTION_DAYS", "30")
    monkeypatch.setenv("SYSTEM_LOG_RETENTION_DAYS", "7")
    old = datetime.now(timezone.utc) - timedelta(days=60)
    now = datetime.now(timezone.utc)
    for when in (old, now):
        row = record_event(db_session, action=AuditAction.BOOK_CREATED, resource_type=ResourceType.BOOK)
        row.occurred_at = when
    db_session.add_all(
        [
            UserSession(user_id="u", client_session_id="old-key-1234", status="logged_out",
                        started_at=old, last_seen_at=old, ended_at=old, expires_at=old),
            UserSession(user_id="u", client_session_id="live-key-1234", status="active",
                        started_at=old, last_seen_at=now, expires_at=now + timedelta(days=1)),
            SystemLogEvent(occurred_at=old, level="ERROR", logger="x", message="old"),
            SystemLogEvent(occurred_at=now, level="ERROR", logger="x", message="new"),
        ]
    )
    db_session.commit()

    result = purge_expired_records(db_session)
    db_session.commit()

    assert (result.audit_logs_purged, result.sessions_purged, result.system_logs_purged) == (1, 1, 1)
    assert db_session.query(AuditLog).count() == 1
    assert db_session.query(UserSession).count() == 1  # active sessions are never purged
    assert db_session.query(SystemLogEvent).count() == 1


def test_purge_bypass_is_scoped_to_its_transaction(db_session, monkeypatch):
    monkeypatch.setenv("AUDIT_RETENTION_DAYS", "30")
    record_event(db_session, action=AuditAction.BOOK_CREATED, resource_type=ResourceType.BOOK)
    db_session.commit()
    purge_expired_records(db_session)
    db_session.commit()
    # After the purge transaction the append-only guard is active again.
    value = db_session.execute(text("SELECT current_setting('libraryapp.audit_purge', true)")).scalar()
    assert value in (None, "", "off")


def test_zero_retention_keeps_audit_history_forever(db_session, monkeypatch):
    monkeypatch.setenv("AUDIT_RETENTION_DAYS", "0")
    row = record_event(db_session, action=AuditAction.BOOK_CREATED, resource_type=ResourceType.BOOK)
    row.occurred_at = datetime.now(timezone.utc) - timedelta(days=3650)
    db_session.commit()
    assert run_maintenance(db_session).audit_logs_purged == 0
    assert db_session.query(AuditLog).count() == 1


def test_database_log_handler_persists_warnings(db_session):
    from app.core.logging_config import DatabaseLogHandler

    handler = DatabaseLogHandler()
    logger = logging.getLogger("app.test.persist")
    logger.addHandler(handler)
    try:
        logger.warning("Disk almost full", extra={"event": "ops.disk", "api_key": "k"})
        logger.info("not persisted")
        assert handler.flush_pending() == 1
    finally:
        logger.removeHandler(handler)

    (row,) = db_session.query(SystemLogEvent).all()
    assert row.level == "WARNING"
    assert row.event == "ops.disk"
    assert row.metadata_json["api_key"] == "[REDACTED]"
