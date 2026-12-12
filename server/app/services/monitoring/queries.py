"""Read models for the monitoring & audit APIs (filtering, paging, stats, CSV)."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Sequence

from sqlalchemy import Select, and_, case, distinct, func, or_, select
from sqlalchemy.orm import Session

from app.core.monitoring_config import MonitoringSettings, monitoring_settings
from app.models.monitoring import AuditLog, SystemLogEvent, UserSession
from app.models.users import User
from app.services.audit.events import AuditAction, NON_BUSINESS_PREFIXES
from app.services.sessions import serialize_session


AUDIT_SORT_COLUMNS = {
    "occurred_at": AuditLog.occurred_at,
    "action": AuditLog.action,
    "user_id": AuditLog.user_id,
    "user_role": AuditLog.user_role,
    "resource_type": AuditLog.resource_type,
    "status": AuditLog.status,
}
SESSION_SORT_COLUMNS = {
    "started_at": UserSession.started_at,
    "last_seen_at": UserSession.last_seen_at,
    "ended_at": UserSession.ended_at,
    "platform": UserSession.platform,
    "status": UserSession.status,
}
LOGIN_HISTORY_ACTIONS = (
    AuditAction.LOGIN,
    AuditAction.LOGIN_FAILED,
    AuditAction.LOGOUT,
    AuditAction.SESSION_EXPIRED,
    AuditAction.SESSION_RESTORED,
)
CSV_COLUMNS = (
    "occurred_at",
    "id",
    "user_id",
    "actor_name",
    "user_name",
    "user_role",
    "action",
    "resource_type",
    "resource_id",
    "subject_user_id",
    "description",
    "status",
    "failure_reason",
    "source",
    "platform",
    "session_id",
    "request_id",
    "ip_address",
    "previous_values",
    "new_values",
    "metadata",
)


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@dataclass
class Page:
    page: int = 1
    limit: int = 25
    sort: str = "occurred_at"
    order: str = "desc"

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


@dataclass
class AuditFilters:
    user_id: str | None = None
    subject_user_id: str | None = None
    involving_user_id: str | None = None
    # Earlier IDs of the same person (admin-created record later linked to
    # their sign-in account); audit rows are immutable so they keep the old ID.
    linked_user_ids: tuple[str, ...] = ()
    user_role: str | None = None
    action: str | None = None
    actions: Sequence[str] | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    status: str | None = None
    source: str | None = None
    platform: str | None = None
    session_id: str | None = None
    request_id: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    search: str | None = None


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def apply_audit_filters(query: Select, filters: AuditFilters) -> Select:
    conditions = []
    if filters.user_id:
        conditions.append(AuditLog.user_id == filters.user_id)
    if filters.subject_user_id:
        conditions.append(AuditLog.subject_user_id == filters.subject_user_id)
    if filters.involving_user_id:
        uids = [filters.involving_user_id, *filters.linked_user_ids]
        conditions.append(
            or_(
                AuditLog.user_id.in_(uids),
                AuditLog.subject_user_id.in_(uids),
                and_(AuditLog.resource_type == "user", AuditLog.resource_id.in_(uids)),
            )
        )
    if filters.user_role:
        conditions.append(AuditLog.user_role == filters.user_role.lower())
    if filters.action:
        action = filters.action.strip()
        if action.endswith((".", "*")):
            conditions.append(AuditLog.action.like(_like(action.rstrip("*"))[1:], escape="\\"))
        else:
            conditions.append(AuditLog.action == action)
    if filters.actions:
        conditions.append(AuditLog.action.in_([str(a) for a in filters.actions]))
    if filters.resource_type:
        conditions.append(AuditLog.resource_type == filters.resource_type)
    if filters.resource_id:
        conditions.append(AuditLog.resource_id == filters.resource_id)
    if filters.status:
        conditions.append(AuditLog.status == filters.status.lower())
    if filters.source:
        conditions.append(AuditLog.source == filters.source.lower())
    if filters.platform:
        conditions.append(AuditLog.platform == filters.platform.lower())
    if filters.session_id:
        conditions.append(AuditLog.session_id == filters.session_id)
    if filters.request_id:
        conditions.append(AuditLog.request_id == filters.request_id)
    if filters.date_from:
        conditions.append(AuditLog.occurred_at >= _aware(filters.date_from))
    if filters.date_to:
        conditions.append(AuditLog.occurred_at <= _aware(filters.date_to))
    if filters.search and filters.search.strip():
        pattern = _like(filters.search.strip())
        conditions.append(
            or_(
                AuditLog.description.ilike(pattern, escape="\\"),
                AuditLog.actor_name.ilike(pattern, escape="\\"),
                AuditLog.action.ilike(pattern, escape="\\"),
                AuditLog.resource_id.ilike(pattern, escape="\\"),
                AuditLog.user_id.ilike(pattern, escape="\\"),
            )
        )
    return query.where(*conditions) if conditions else query


UserDirectory = dict[str, tuple[str | None, str | None]]


def user_directory(db: Session, rows: Sequence[AuditLog]) -> UserDirectory:
    """Current name/email for the actors and subjects of *rows* (one query)."""

    ids = {value for row in rows for value in (row.user_id, row.subject_user_id) if value}
    if not ids:
        return {}
    result = db.execute(select(User.id, User.name, User.email).where(User.id.in_(ids)))
    return {user_id: (name, email) for user_id, name, email in result}


def serialize_audit(
    row: AuditLog, *, detail: bool = False, directory: UserDirectory | None = None
) -> dict[str, Any]:
    directory = directory or {}
    user_name, user_email = directory.get(row.user_id or "", (None, None))
    subject_name, _ = directory.get(row.subject_user_id or "", (None, None))
    data = {
        "id": row.id,
        "occurred_at": row.occurred_at,
        "user_id": row.user_id,
        "user_role": row.user_role,
        "actor_name": row.actor_name,
        # Current profile from the users table (null when the user was deleted
        # or never provisioned); actor_name is the snapshot taken at the time.
        "user_name": user_name,
        "user_email": user_email,
        "subject_name": subject_name,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "subject_user_id": row.subject_user_id,
        "description": row.description,
        "status": row.status,
        "failure_reason": row.failure_reason,
        "source": row.source,
        "platform": row.platform,
        "session_id": row.session_id,
        "request_id": row.request_id,
    }
    if detail:
        data.update(
            {
                "ip_address": row.ip_address,
                "previous_values": row.previous_values,
                "new_values": row.new_values,
                "metadata": row.metadata_json or {},
            }
        )
    else:
        data["has_changes"] = bool(row.previous_values or row.new_values)
    return data


def linked_user_ids(db: Session, user_id: str) -> tuple[str, ...]:
    """Previous user IDs merged into *user_id* by account linking."""

    rows = db.execute(
        select(AuditLog.previous_values).where(
            AuditLog.action == AuditAction.USER_ACCOUNT_LINKED.value,
            AuditLog.resource_type == "user",
            AuditLog.resource_id == user_id,
            AuditLog.status == "success",
        )
    ).scalars()
    previous = {
        str(values.get("user_id"))
        for values in rows
        if isinstance(values, dict) and values.get("user_id")
    }
    previous.discard(user_id)
    return tuple(sorted(previous))


def list_audit_logs(db: Session, filters: AuditFilters, page: Page) -> dict[str, Any]:
    base = apply_audit_filters(select(AuditLog), filters)
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    column = AUDIT_SORT_COLUMNS.get(page.sort, AuditLog.occurred_at)
    ordering = column.asc() if page.order == "asc" else column.desc()
    rows = (
        db.execute(base.order_by(ordering, AuditLog.id.desc()).offset(page.offset).limit(page.limit))
        .scalars()
        .all()
    )
    directory = user_directory(db, rows)
    return {
        "data": [serialize_audit(row, directory=directory) for row in rows],
        "totalCount": total,
        "pagination": {"page": page.page, "limit": page.limit, "total": total},
    }


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        text = value.isoformat()
    elif isinstance(value, (dict, list)):
        text = json.dumps(value, default=str, sort_keys=True)
    else:
        text = str(value)
    # Neutralise spreadsheet formula injection (OWASP CSV injection).
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return text


def export_audit_csv(db: Session, filters: AuditFilters, max_rows: int) -> Iterator[str]:
    query = (
        apply_audit_filters(select(AuditLog), filters)
        .order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
        .limit(max_rows)
        .execution_options(yield_per=500)
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    yield buffer.getvalue()
    names: UserDirectory = {}
    for row in db.execute(query).scalars():
        buffer.seek(0)
        buffer.truncate(0)
        if row.user_id and row.user_id not in names:
            found = db.execute(
                select(User.name, User.email).where(User.id == row.user_id)
            ).first()
            names[row.user_id] = (found.name, found.email) if found else (None, None)
        values = {
            **serialize_audit(row, detail=True, directory=names),
            "metadata": row.metadata_json or {},
        }
        writer.writerow([_csv_cell(values.get(column)) for column in CSV_COLUMNS])
        yield buffer.getvalue()


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #
@dataclass
class SessionFilters:
    user_id: str | None = None
    status: str | None = None
    presence: str | None = None
    platform: str | None = None
    source: str | None = None
    user_role: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    search: str | None = None
    active_only: bool = False


def _presence_conditions(presence: str, settings: MonitoringSettings, now: datetime):
    online_cut = now - timedelta(seconds=settings.presence_online_seconds)
    away_cut = now - timedelta(seconds=settings.presence_away_seconds)
    live = and_(UserSession.status == "active", UserSession.expires_at > now)
    if presence == "online":
        return and_(live, UserSession.last_seen_at >= online_cut)
    if presence == "away":
        return and_(live, UserSession.last_seen_at < online_cut, UserSession.last_seen_at >= away_cut)
    if presence == "offline":
        return and_(live, UserSession.last_seen_at < away_cut)
    if presence == "expired":
        return or_(
            UserSession.status == "expired",
            and_(UserSession.status == "active", UserSession.expires_at <= now),
        )
    if presence == "logged_out":
        return UserSession.status == "logged_out"
    return None


def list_sessions(db: Session, filters: SessionFilters, page: Page) -> dict[str, Any]:
    settings = monitoring_settings()
    now = datetime.now(timezone.utc)
    query = select(UserSession, User.name, User.email).outerjoin(User, User.id == UserSession.user_id)
    conditions = []
    if filters.active_only:
        conditions.append(and_(UserSession.status == "active", UserSession.expires_at > now))
    if filters.user_id:
        conditions.append(UserSession.user_id == filters.user_id)
    if filters.status:
        conditions.append(UserSession.status == filters.status)
    if filters.presence:
        condition = _presence_conditions(filters.presence, settings, now)
        if condition is not None:
            conditions.append(condition)
    if filters.platform:
        conditions.append(UserSession.platform == filters.platform.lower())
    if filters.source:
        conditions.append(UserSession.app_source == filters.source.lower())
    if filters.user_role:
        conditions.append(UserSession.user_role == filters.user_role.lower())
    if filters.date_from:
        conditions.append(UserSession.started_at >= _aware(filters.date_from))
    if filters.date_to:
        conditions.append(UserSession.started_at <= _aware(filters.date_to))
    if filters.search and filters.search.strip():
        pattern = _like(filters.search.strip())
        conditions.append(
            or_(
                UserSession.actor_name.ilike(pattern, escape="\\"),
                UserSession.user_id.ilike(pattern, escape="\\"),
                User.name.ilike(pattern, escape="\\"),
                User.email.ilike(pattern, escape="\\"),
                UserSession.device_model.ilike(pattern, escape="\\"),
            )
        )
    if conditions:
        query = query.where(*conditions)
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    column = SESSION_SORT_COLUMNS.get(page.sort, UserSession.last_seen_at)
    ordering = column.asc().nullslast() if page.order == "asc" else column.desc().nullslast()
    rows = db.execute(
        query.order_by(ordering, UserSession.id).offset(page.offset).limit(page.limit)
    ).all()
    data = []
    for session, name, email in rows:
        item = serialize_session(session, settings)
        item["user_name"] = name or session.actor_name
        item["user_email"] = email
        data.append(item)
    return {
        "data": data,
        "totalCount": total,
        "pagination": {"page": page.page, "limit": page.limit, "total": total},
    }


# --------------------------------------------------------------------------- #
# Overview statistics
# --------------------------------------------------------------------------- #
def local_day_start(now: datetime, tz_offset_minutes: int) -> datetime:
    """UTC instant of local midnight. ``tz_offset_minutes`` uses the JavaScript
    ``Date.getTimezoneOffset()`` convention (UTC minus local time)."""

    local_now = now - timedelta(minutes=tz_offset_minutes)
    local_midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return local_midnight + timedelta(minutes=tz_offset_minutes)


def overview_stats(db: Session, *, tz_offset_minutes: int = 0, trend_days: int = 14) -> dict[str, Any]:
    settings = monitoring_settings()
    now = datetime.now(timezone.utc)
    online_cut = now - timedelta(seconds=settings.presence_online_seconds)
    away_cut = now - timedelta(seconds=settings.presence_away_seconds)
    live = and_(UserSession.status == "active", UserSession.expires_at > now)

    presence = db.execute(
        select(
            func.count(distinct(case((UserSession.last_seen_at >= online_cut, UserSession.user_id)))),
            func.count(
                distinct(
                    case(
                        (
                            and_(UserSession.last_seen_at < online_cut, UserSession.last_seen_at >= away_cut),
                            UserSession.user_id,
                        )
                    )
                )
            ),
            func.count(UserSession.id),
            func.count(distinct(UserSession.user_id)),
        ).where(live)
    ).one()
    platforms = db.execute(
        select(UserSession.platform, func.count(UserSession.id))
        .where(live)
        .group_by(UserSession.platform)
    ).all()

    today = local_day_start(now, tz_offset_minutes)
    business = and_(*[~AuditLog.action.like(f"{prefix}%") for prefix in NON_BUSINESS_PREFIXES])
    today_counts = db.execute(
        select(
            func.count(case((AuditLog.action == AuditAction.LOGIN.value, 1))),
            func.count(case((AuditLog.action == AuditAction.LOGIN_FAILED.value, 1))),
            func.count(case((and_(business, AuditLog.status == "success"), 1))),
            func.count(case((and_(AuditLog.action == AuditAction.RESERVATION_CREATED.value, AuditLog.status == "success"), 1))),
            func.count(case((and_(AuditLog.action == AuditAction.LOAN_BORROWED.value, AuditLog.status == "success"), 1))),
            func.count(case((and_(AuditLog.action == AuditAction.LOAN_RETURNED.value, AuditLog.status == "success"), 1))),
            func.count(case((AuditLog.status == "failure", 1))),
            func.count(case((AuditLog.action == AuditAction.ACCESS_DENIED.value, 1))),
        ).where(AuditLog.occurred_at >= today)
    ).one()

    recent_admin = (
        db.execute(
            select(AuditLog)
            .where(AuditLog.user_role == "admin", ~AuditLog.action.like("audit.%"))
            .order_by(AuditLog.occurred_at.desc())
            .limit(8)
        )
        .scalars()
        .all()
    )
    admin_directory = user_directory(db, recent_admin)
    recent_errors = (
        db.execute(
            select(SystemLogEvent)
            .where(SystemLogEvent.level.in_(("ERROR", "CRITICAL")))
            .order_by(SystemLogEvent.occurred_at.desc())
            .limit(5)
        )
        .scalars()
        .all()
    )
    errors_today = db.execute(
        select(func.count(SystemLogEvent.id)).where(
            SystemLogEvent.level.in_(("ERROR", "CRITICAL")), SystemLogEvent.occurred_at >= today
        )
    ).scalar_one()

    trend_start = today - timedelta(days=max(1, trend_days) - 1)
    local_day = func.date(
        func.timezone("UTC", AuditLog.occurred_at)
        - func.make_interval(0, 0, 0, 0, 0, tz_offset_minutes)
    )
    trend_rows = db.execute(
        select(
            local_day.label("day"),
            func.count(case((AuditLog.action == AuditAction.LOGIN.value, 1))).label("logins"),
            func.count(case((and_(AuditLog.action == AuditAction.LOAN_BORROWED.value, AuditLog.status == "success"), 1))).label("loans"),
            func.count(case((and_(AuditLog.action == AuditAction.RESERVATION_CREATED.value, AuditLog.status == "success"), 1))).label("reservations"),
            func.count(case((AuditLog.status == "failure", 1))).label("failures"),
            func.count(AuditLog.id).label("total"),
        )
        .where(AuditLog.occurred_at >= trend_start)
        .group_by("day")
        .order_by("day")
    ).all()
    by_day = {row.day.isoformat(): row for row in trend_rows}
    trend = []
    first_local_day = (trend_start - timedelta(minutes=tz_offset_minutes)).date()
    for offset in range(max(1, trend_days)):
        day = (first_local_day + timedelta(days=offset)).isoformat()
        row = by_day.get(day)
        trend.append(
            {
                "date": day,
                "logins": row.logins if row else 0,
                "loans": row.loans if row else 0,
                "reservations": row.reservations if row else 0,
                "failures": row.failures if row else 0,
                "total": row.total if row else 0,
            }
        )

    return {
        "generated_at": now,
        "day_start": today,
        "online_users": presence[0],
        "away_users": presence[1],
        "active_sessions": presence[2],
        "signed_in_users": presence[3],
        "sessions_by_platform": {platform: count for platform, count in platforms},
        "today": {
            "logins": today_counts[0],
            "failed_logins": today_counts[1],
            "business_activities": today_counts[2],
            "reservations": today_counts[3],
            "loans": today_counts[4],
            "returns": today_counts[5],
            "failures": today_counts[6],
            "access_denied": today_counts[7],
            "system_errors": errors_today,
        },
        "recent_admin_activity": [
            serialize_audit(row, directory=admin_directory) for row in recent_admin
        ],
        "recent_system_errors": [serialize_system_log(row) for row in recent_errors],
        "trend": trend,
        "presence_thresholds": {
            "online_seconds": settings.presence_online_seconds,
            "away_seconds": settings.presence_away_seconds,
        },
    }


# --------------------------------------------------------------------------- #
# System logs
# --------------------------------------------------------------------------- #
@dataclass
class SystemLogFilters:
    levels: Sequence[str] | None = None
    logger: str | None = None
    event: str | None = None
    request_id: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    search: str | None = None


def serialize_system_log(row: SystemLogEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "occurred_at": row.occurred_at,
        "level": row.level,
        "logger": row.logger,
        "message": row.message,
        "event": row.event,
        "request_id": row.request_id,
        "user_id": row.user_id,
        "method": row.method,
        "path": row.path,
        "status_code": row.status_code,
        "exception_type": row.exception_type,
        "instance": row.instance,
        "metadata": row.metadata_json or {},
    }


def list_system_logs(db: Session, filters: SystemLogFilters, page: Page) -> dict[str, Any]:
    query = select(SystemLogEvent)
    conditions = []
    if filters.levels:
        conditions.append(SystemLogEvent.level.in_([level.upper() for level in filters.levels]))
    if filters.logger:
        conditions.append(SystemLogEvent.logger.ilike(_like(filters.logger), escape="\\"))
    if filters.event:
        conditions.append(SystemLogEvent.event == filters.event)
    if filters.request_id:
        conditions.append(SystemLogEvent.request_id == filters.request_id)
    if filters.date_from:
        conditions.append(SystemLogEvent.occurred_at >= _aware(filters.date_from))
    if filters.date_to:
        conditions.append(SystemLogEvent.occurred_at <= _aware(filters.date_to))
    if filters.search and filters.search.strip():
        pattern = _like(filters.search.strip())
        conditions.append(
            or_(
                SystemLogEvent.message.ilike(pattern, escape="\\"),
                SystemLogEvent.path.ilike(pattern, escape="\\"),
                SystemLogEvent.exception_type.ilike(pattern, escape="\\"),
            )
        )
    if conditions:
        query = query.where(*conditions)
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    ordering = SystemLogEvent.occurred_at.asc() if page.order == "asc" else SystemLogEvent.occurred_at.desc()
    rows = db.execute(query.order_by(ordering, SystemLogEvent.id).offset(page.offset).limit(page.limit)).scalars().all()
    return {
        "data": [serialize_system_log(row) for row in rows],
        "totalCount": total,
        "pagination": {"page": page.page, "limit": page.limit, "total": total},
    }
