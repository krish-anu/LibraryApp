"""Configuration for logging, auditing, session tracking and retention.

Values are read from the environment on every call so they can be tuned per
deployment (and per test) without code changes. All durations are validated
and clamped to sane bounds.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _int_env(name: str, default: int, minimum: int, maximum: int | None = None) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _csv_env(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class MonitoringSettings:
    heartbeat_interval_seconds: int
    heartbeat_min_write_seconds: int
    presence_online_seconds: int
    presence_away_seconds: int
    session_idle_timeout_minutes: int
    audit_retention_days: int
    session_retention_days: int
    system_log_retention_days: int
    maintenance_enabled: bool
    maintenance_interval_seconds: int
    audit_failure_max_per_minute: int
    audit_export_max_rows: int
    audit_read_scopes: tuple[str, ...]
    audit_export_scopes: tuple[str, ...]
    audit_notifications: bool


def monitoring_settings() -> MonitoringSettings:
    online = _int_env("PRESENCE_ONLINE_SECONDS", 120, 30, 3600)
    away = _int_env("PRESENCE_AWAY_SECONDS", 300, online + 1, 86400)
    return MonitoringSettings(
        heartbeat_interval_seconds=_int_env("SESSION_HEARTBEAT_INTERVAL_SECONDS", 60, 15, 3600),
        heartbeat_min_write_seconds=_int_env("SESSION_HEARTBEAT_MIN_WRITE_SECONDS", 30, 0, 3600),
        presence_online_seconds=online,
        presence_away_seconds=away,
        session_idle_timeout_minutes=_int_env(
            "SESSION_IDLE_TIMEOUT_MINUTES", 1440, 5, 60 * 24 * 90
        ),
        audit_retention_days=_int_env("AUDIT_RETENTION_DAYS", 365, 0),
        session_retention_days=_int_env("SESSION_RETENTION_DAYS", 180, 0),
        system_log_retention_days=_int_env("SYSTEM_LOG_RETENTION_DAYS", 30, 0),
        maintenance_enabled=_bool_env("MONITORING_MAINTENANCE_ENABLED", True),
        maintenance_interval_seconds=_int_env(
            "MONITORING_MAINTENANCE_INTERVAL_SECONDS", 300, 30, 86400
        ),
        audit_failure_max_per_minute=_int_env("AUDIT_FAILURE_MAX_PER_MINUTE", 300, 1),
        audit_export_max_rows=_int_env("AUDIT_EXPORT_MAX_ROWS", 10000, 1, 100000),
        audit_read_scopes=_csv_env("AUDIT_READ_SCOPES", "audit_read,users_read"),
        audit_export_scopes=_csv_env("AUDIT_EXPORT_SCOPES", "audit_export,users_manage"),
        audit_notifications=_bool_env("AUDIT_NOTIFICATIONS", True),
    )
