"""Centralised structured (JSON) application logging.

* Every record is emitted to stdout as one JSON object (``LOG_FORMAT=json``,
  the default) or a readable line (``LOG_FORMAT=text``) for local work. The
  stdout stream is the operational log of record: ship it to the platform's
  log service (Docker/Kubernetes/Vercel/CloudWatch, ...) where retention and
  access control are enforced.
* Request correlation ID, user ID and session ID are attached automatically
  from :mod:`app.core.request_context`.
* Secrets are redacted and user-controlled text is neutralised against log
  injection before it is written anywhere.
* WARNING+ records are additionally persisted to ``system_log_events`` by a
  bounded, rate-limited background writer so administrators can review
  operational errors from the dashboard. The writer never blocks a request:
  when its queue is full records are dropped (and counted) rather than slowing
  the API down.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any

from .redaction import redact, redact_secrets_in_text, sanitize_text
from .request_context import get_request_context


_STANDARD_ATTRS = set(
    vars(logging.LogRecord("x", logging.INFO, "x", 0, "x", None, None)).keys()
) | {"message", "asctime", "taskName"}
_INSTANCE = sanitize_text(os.getenv("INSTANCE_NAME") or socket.gethostname(), 120)
_configured = False
_configure_lock = threading.Lock()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="milliseconds")


def _record_extras(record: logging.LogRecord) -> dict[str, Any]:
    return {
        key: value
        for key, value in record.__dict__.items()
        if key not in _STANDARD_ATTRS and not key.startswith("_")
    }


class RequestContextFilter(logging.Filter):
    """Attach correlation/user identifiers from the active request."""

    def filter(self, record: logging.LogRecord) -> bool:
        context = get_request_context()
        if context is not None:
            if not hasattr(record, "request_id"):
                record.request_id = context.request_id
            if context.user_id and not hasattr(record, "user_id"):
                record.user_id = context.user_id
            if context.claimed_session_id and not hasattr(record, "session_id"):
                record.session_id = context.claimed_session_id
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": _iso(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": sanitize_text(record.getMessage(), 4000),
            "instance": _INSTANCE,
        }
        extras = redact(_record_extras(record))
        if isinstance(extras, dict):
            payload.update(extras)
        if record.exc_info and record.exc_info[0] is not None:
            exc_type, exc_value, _ = record.exc_info
            payload["exception"] = {
                "type": exc_type.__name__,
                "message": sanitize_text(exc_value, 1000),
                "stack": redact_secrets_in_text(self.formatException(record.exc_info)),
            }
        return json.dumps(payload, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s [%(name)s] %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        extras = _record_extras(record)
        if extras:
            base += " " + json.dumps(redact(extras), default=str)
        return redact_secrets_in_text(base)


class DatabaseLogHandler(logging.Handler):
    """Persist WARNING+ records to ``system_log_events`` asynchronously."""

    def __init__(
        self,
        level: int = logging.WARNING,
        *,
        queue_size: int = 1000,
        max_per_minute: int = 120,
        batch_size: int = 50,
    ) -> None:
        super().__init__(level)
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=queue_size)
        self._max_per_minute = max_per_minute
        self._batch_size = batch_size
        self._window_started = time.monotonic()
        self._window_count = 0
        self._dropped = 0
        self._rate_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.addFilter(RequestContextFilter())

    # -- producer side ---------------------------------------------------- #
    def _allow(self) -> bool:
        with self._rate_lock:
            now = time.monotonic()
            if now - self._window_started >= 60:
                self._window_started = now
                self._window_count = 0
            if self._window_count >= self._max_per_minute:
                self._dropped += 1
                return False
            self._window_count += 1
            return True

    def to_row(self, record: logging.LogRecord) -> dict[str, Any]:
        extras = _record_extras(record)
        exception_type = None
        if record.exc_info and record.exc_info[0] is not None:
            exception_type = record.exc_info[0].__name__
        exception_type = exception_type or extras.pop("exception_type", None)
        status_code = extras.pop("status_code", None)
        metadata = redact(
            {
                key: value
                for key, value in extras.items()
                if key
                not in {"request_id", "user_id", "session_id", "method", "path", "event", "route"}
            }
        )
        return {
            "occurred_at": datetime.fromtimestamp(record.created, tz=timezone.utc),
            "level": record.levelname,
            "logger": sanitize_text(record.name, 200),
            # Only the developer-authored message is stored; raw exception
            # text and stack traces stay in the access-controlled stdout logs.
            "message": sanitize_text(record.getMessage(), 2000),
            "event": sanitize_text(extras.get("event"), 120) or None,
            "request_id": sanitize_text(extras.get("request_id"), 64) or None,
            "user_id": sanitize_text(extras.get("user_id"), 200) or None,
            "method": sanitize_text(extras.get("method"), 10) or None,
            "path": sanitize_text(extras.get("route") or extras.get("path"), 300) or None,
            "status_code": status_code if isinstance(status_code, int) else None,
            "exception_type": sanitize_text(exception_type, 200) or None,
            "instance": _INSTANCE,
            "metadata_json": metadata if isinstance(metadata, dict) else {},
        }

    def emit(self, record: logging.LogRecord) -> None:
        # Records produced while writing to the database must never loop back.
        if record.name.startswith(("sqlalchemy", "app.core.logging_config")):
            return
        if getattr(record, "skip_db_log", False):
            return
        if not self._allow():
            return
        try:
            self._queue.put_nowait(self.to_row(record))
        except queue.Full:
            with self._rate_lock:
                self._dropped += 1
        except Exception:  # pragma: no cover - logging must never raise
            self.handleError(record)

    # -- consumer side ---------------------------------------------------- #
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="system-log-writer", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        self.flush_pending()

    def _drain(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        while len(rows) < self._batch_size:
            try:
                rows.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return rows

    def flush_pending(self) -> int:
        """Write every queued record now (used at shutdown and in tests)."""

        written = 0
        while True:
            rows = self._drain()
            if not rows:
                return written
            written += self._write(rows)

    def _write(self, rows: list[dict[str, Any]]) -> int:
        try:
            from app.db import SessionLocal
            from app.models.monitoring import SystemLogEvent

            with SessionLocal() as session:
                session.add_all(SystemLogEvent(**row) for row in rows)
                session.commit()
            return len(rows)
        except Exception as exc:
            # Fall back to stderr; never recurse into the logging system.
            sys.stderr.write(
                json.dumps(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "level": "ERROR",
                        "logger": "app.core.logging_config",
                        "message": "Failed to persist system log events",
                        "dropped": len(rows),
                        "exception_type": type(exc).__name__,
                    }
                )
                + "\n"
            )
            return 0

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                first = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            rows = [first, *self._drain()]
            self._write(rows)
            with self._rate_lock:
                dropped, self._dropped = self._dropped, 0
            if dropped:
                sys.stderr.write(
                    json.dumps(
                        {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "level": "WARNING",
                            "logger": "app.core.logging_config",
                            "message": "System log events dropped by rate limit or full queue",
                            "dropped": dropped,
                        }
                    )
                    + "\n"
                )


_db_handler: DatabaseLogHandler | None = None


def database_log_handler() -> DatabaseLogHandler | None:
    return _db_handler


def _level(name: str, default: str) -> int:
    value = (os.getenv(name) or default).strip().upper()
    return logging.getLevelName(value) if isinstance(logging.getLevelName(value), int) else logging.INFO


def configure_logging(force: bool = False) -> None:
    """Configure root logging once per process (idempotent)."""

    global _configured, _db_handler
    with _configure_lock:
        if _configured and not force:
            return

        root = logging.getLogger()
        root.setLevel(_level("LOG_LEVEL", "INFO"))
        for handler in list(root.handlers):
            if getattr(handler, "_libraryapp", False):
                root.removeHandler(handler)

        stream = logging.StreamHandler(sys.stdout)
        stream._libraryapp = True  # type: ignore[attr-defined]
        log_format = (os.getenv("LOG_FORMAT") or "json").strip().lower()
        stream.setFormatter(TextFormatter() if log_format == "text" else JsonFormatter())
        stream.addFilter(RequestContextFilter())
        root.addHandler(stream)

        # Route uvicorn's own loggers through the same structured handler.
        # Our middleware already logs every request with a correlation ID, so
        # the duplicate uvicorn access log is disabled unless requested.
        for name in ("uvicorn", "uvicorn.error"):
            uv_logger = logging.getLogger(name)
            uv_logger.handlers.clear()
            uv_logger.propagate = True
        access = logging.getLogger("uvicorn.access")
        access.handlers.clear()
        access.propagate = True
        if (os.getenv("LOG_UVICORN_ACCESS") or "false").strip().lower() not in {"1", "true", "yes", "on"}:
            access.setLevel(logging.WARNING)
        # SQL statement logging can contain bound values; keep it quiet.
        logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
        logging.getLogger("httpx").setLevel(logging.WARNING)

        if _db_handler is not None:
            root.removeHandler(_db_handler)
            _db_handler.stop(timeout=1.0)
            _db_handler = None
        if (os.getenv("SYSTEM_LOG_DB_ENABLED") or "true").strip().lower() in {"1", "true", "yes", "on"}:
            handler = DatabaseLogHandler(
                level=_level("SYSTEM_LOG_DB_LEVEL", "WARNING"),
                max_per_minute=max(1, int(os.getenv("SYSTEM_LOG_DB_MAX_PER_MINUTE", "120") or 120)),
            )
            handler._libraryapp = True  # type: ignore[attr-defined]
            root.addHandler(handler)
            _db_handler = handler

        _configured = True


def start_background_log_writer() -> None:
    if _db_handler is not None:
        _db_handler.start()


def stop_background_log_writer() -> None:
    if _db_handler is not None:
        _db_handler.stop()
