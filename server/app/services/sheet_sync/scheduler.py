from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from app.db import SessionLocal
from app.models.settings import Settings
from app.routers.settings import _get_or_create_settings_row
from .service import env_spreadsheet_id, run_sheet_sync


logger = logging.getLogger(__name__)


class SheetSyncScheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._running = False

    async def start(self) -> None:
        if self._task:
            return
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if not task:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(3600)
            if self._running:
                continue
            self._running = True
            try:
                await asyncio.to_thread(self._run_if_due)
            except Exception:
                logger.error(
                    "Scheduled sheet sync crashed",
                    exc_info=True,
                    extra={"event": "background_task.failed", "task": "sheet_sync"},
                )
            finally:
                self._running = False

    def _run_if_due(self) -> None:
        db = SessionLocal()
        try:
            settings = _get_or_create_settings_row(db)
            if not settings.sheet_sync_enabled or not env_spreadsheet_id():
                return

            interval = max(1, int(settings.sheet_sync_interval_days or 30))
            last_sync = settings.sheet_last_sync_at
            if last_sync and datetime.utcnow() - last_sync < timedelta(days=interval):
                return

            try:
                run_sheet_sync(db, settings)
            except Exception as exc:
                logger.warning(
                    "Scheduled sheet sync failed",
                    extra={
                        "event": "background_task.failed",
                        "task": "sheet_sync",
                        "exception_type": type(exc).__name__,
                    },
                )
                settings.sheet_last_sync_at = datetime.utcnow()
                settings.sheet_last_sync_status = "failed"
                settings.sheet_last_sync_message = str(exc)
                db.commit()
        finally:
            db.close()


sheet_sync_scheduler = SheetSyncScheduler()
