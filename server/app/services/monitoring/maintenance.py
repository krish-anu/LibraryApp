"""Session expiry and retention clean-up for monitoring data.

Runs periodically inside each API process. A PostgreSQL transaction-level
advisory lock makes sure only one instance performs a run at a time, so
multiple backend replicas are safe without an external scheduler.

Audit records are append-only; the purge is the *only* code path allowed to
delete them. It enables ``libraryapp.audit_purge`` with ``SET LOCAL`` so the
bypass is scoped to its own transaction, and only rows older than
``AUDIT_RETENTION_DAYS`` are removed (``0`` keeps audit history forever).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.monitoring_config import monitoring_settings
from app.models.monitoring import AUDIT_PURGE_SETTING
from app.services.sessions import expire_idle_sessions


logger = logging.getLogger(__name__)
MAINTENANCE_LOCK_KEY = 7_340_021  # arbitrary, stable advisory-lock key
PURGE_BATCH_SIZE = 5000


@dataclass
class MaintenanceResult:
    ran: bool = False
    sessions_expired: int = 0
    audit_logs_purged: int = 0
    sessions_purged: int = 0
    system_logs_purged: int = 0


def _purge(db: Session, sql: str, days: int) -> int:
    total = 0
    while True:
        deleted = db.execute(text(sql), {"days": days, "batch": PURGE_BATCH_SIZE}).rowcount or 0
        total += deleted
        if deleted < PURGE_BATCH_SIZE:
            return total


def purge_expired_records(db: Session) -> MaintenanceResult:
    """Delete monitoring data older than the configured retention windows."""

    settings = monitoring_settings()
    result = MaintenanceResult(ran=True)
    if settings.audit_retention_days > 0:
        db.execute(text(f"SET LOCAL {AUDIT_PURGE_SETTING} = 'on'"))
        result.audit_logs_purged = _purge(
            db,
            "DELETE FROM audit_logs WHERE id IN (SELECT id FROM audit_logs "
            "WHERE occurred_at < now() - make_interval(days => :days) LIMIT :batch)",
            settings.audit_retention_days,
        )
        db.execute(text(f"SET LOCAL {AUDIT_PURGE_SETTING} = 'off'"))
    if settings.session_retention_days > 0:
        result.sessions_purged = _purge(
            db,
            "DELETE FROM user_sessions WHERE id IN (SELECT id FROM user_sessions "
            "WHERE status <> 'active' AND coalesce(ended_at, last_seen_at) "
            "< now() - make_interval(days => :days) LIMIT :batch)",
            settings.session_retention_days,
        )
    if settings.system_log_retention_days > 0:
        result.system_logs_purged = _purge(
            db,
            "DELETE FROM system_log_events WHERE id IN (SELECT id FROM system_log_events "
            "WHERE occurred_at < now() - make_interval(days => :days) LIMIT :batch)",
            settings.system_log_retention_days,
        )
    return result


def run_maintenance(db: Session, *, purge: bool = True) -> MaintenanceResult:
    """Expire idle sessions and apply retention in one locked transaction."""

    acquired = db.execute(
        text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": MAINTENANCE_LOCK_KEY}
    ).scalar()
    if not acquired:
        db.rollback()
        return MaintenanceResult(ran=False)
    try:
        expired = expire_idle_sessions(db)
        result = purge_expired_records(db) if purge else MaintenanceResult(ran=True)
        result.sessions_expired = expired
        db.commit()
    except Exception:
        db.rollback()
        raise
    if any((result.sessions_expired, result.audit_logs_purged, result.sessions_purged, result.system_logs_purged)):
        logger.info(
            "Monitoring maintenance completed",
            extra={"event": "monitoring.maintenance", **asdict(result)},
        )
    return result


class MonitoringMaintenanceScheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._runs = 0

    async def start(self) -> None:
        settings = monitoring_settings()
        if self._task or not settings.maintenance_enabled:
            return
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if not task:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(monitoring_settings().maintenance_interval_seconds)
            # Retention purges are heavier; run them every 12th cycle
            # (hourly with the default 5 minute interval).
            purge = self._runs % 12 == 0
            self._runs += 1
            try:
                await asyncio.to_thread(self._run_once, purge)
            except Exception:
                logger.error(
                    "Monitoring maintenance task failed",
                    exc_info=True,
                    extra={"event": "background_task.failed", "task": "monitoring_maintenance"},
                )

    @staticmethod
    def _run_once(purge: bool) -> None:
        from app.db import SessionLocal

        with SessionLocal() as db:
            run_maintenance(db, purge=purge)


monitoring_maintenance_scheduler = MonitoringMaintenanceScheduler()
