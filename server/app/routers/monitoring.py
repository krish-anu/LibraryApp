"""Administrator APIs for audit logs, sessions, activity and system logs.

All routes require an administrator *and* one of the configurable audit
scopes (``AUDIT_READ_SCOPES`` / ``AUDIT_EXPORT_SCOPES``). Access to
individual audit records, user activity histories and CSV exports is itself
audited.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, require_admin_scope, verify_access_token
from app.core.monitoring_config import monitoring_settings
from app.models.monitoring import AuditLog
from app.services.audit import (
    AuditAction,
    ResourceType,
    event_catalog,
    record_independent_event,
)
from app.services.monitoring.queries import (
    LOGIN_HISTORY_ACTIONS,
    AuditFilters,
    Page,
    SessionFilters,
    SystemLogFilters,
    export_audit_csv,
    linked_user_ids,
    list_audit_logs,
    list_sessions,
    list_system_logs,
    overview_stats,
    serialize_audit,
    user_directory,
)


router = APIRouter(prefix="/monitoring", tags=["monitoring"])

SortOrder = Literal["asc", "desc"]
Presence = Literal["online", "away", "offline", "expired", "logged_out"]


async def require_audit_reader(identity: dict = Depends(verify_access_token)) -> dict:
    checker = require_admin_scope(*monitoring_settings().audit_read_scopes)
    return await checker(identity=identity)


async def require_audit_exporter(identity: dict = Depends(verify_access_token)) -> dict:
    checker = require_admin_scope(*monitoring_settings().audit_export_scopes)
    return await checker(identity=identity)


def audit_filters(
    user_id: Optional[str] = Query(default=None, max_length=200),
    user_role: Optional[Literal["admin", "member", "user", "system"]] = None,
    action: Optional[str] = Query(default=None, max_length=80),
    resource_type: Optional[str] = Query(default=None, max_length=40),
    resource_id: Optional[str] = Query(default=None, max_length=200),
    status: Optional[Literal["success", "failure"]] = None,
    source: Optional[Literal["mobile", "admin", "api", "system"]] = None,
    platform: Optional[str] = Query(default=None, max_length=20),
    session_id: Optional[str] = Query(default=None, max_length=64),
    request_id: Optional[str] = Query(default=None, max_length=64),
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    search: Optional[str] = Query(default=None, max_length=200),
) -> AuditFilters:
    return AuditFilters(
        user_id=user_id,
        user_role=user_role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        status=status,
        source=source,
        platform=platform,
        session_id=session_id,
        request_id=request_id,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )


def audit_page(
    page: int = Query(default=1, ge=1, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    sort: Literal["occurred_at", "action", "user_id", "user_role", "resource_type", "status"] = "occurred_at",
    order: SortOrder = "desc",
) -> Page:
    return Page(page=page, limit=limit, sort=sort, order=order)


def session_page(
    page: int = Query(default=1, ge=1, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    sort: Literal["started_at", "last_seen_at", "ended_at", "platform", "status"] = "last_seen_at",
    order: SortOrder = "desc",
) -> Page:
    return Page(page=page, limit=limit, sort=sort, order=order)


def _filters_metadata(filters: AuditFilters) -> dict:
    return {
        key: (value.isoformat() if isinstance(value, datetime) else value)
        for key, value in vars(filters).items()
        if value not in (None, "", [], ())
    }


@router.get("/config")
def get_monitoring_config(_admin: dict = Depends(require_audit_reader)):
    settings = monitoring_settings()
    return {
        "heartbeat_interval_seconds": settings.heartbeat_interval_seconds,
        "presence_online_seconds": settings.presence_online_seconds,
        "presence_away_seconds": settings.presence_away_seconds,
        "session_idle_timeout_minutes": settings.session_idle_timeout_minutes,
        "audit_retention_days": settings.audit_retention_days,
        "session_retention_days": settings.session_retention_days,
        "system_log_retention_days": settings.system_log_retention_days,
        "audit_export_max_rows": settings.audit_export_max_rows,
    }


@router.get("/events")
def list_event_types(_admin: dict = Depends(require_audit_reader)):
    return {"data": event_catalog()}


@router.get("/overview")
def get_overview(
    tz_offset_minutes: int = Query(default=0, ge=-840, le=840),
    trend_days: int = Query(default=14, ge=1, le=90),
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    return overview_stats(db, tz_offset_minutes=tz_offset_minutes, trend_days=trend_days)


@router.get("/audit-logs")
def get_audit_logs(
    filters: AuditFilters = Depends(audit_filters),
    page: Page = Depends(audit_page),
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    return list_audit_logs(db, filters, page)


@router.get("/audit-logs/export")
def export_audit_logs(
    filters: AuditFilters = Depends(audit_filters),
    _admin: dict = Depends(require_audit_exporter),
    db: Session = Depends(get_db),
):
    max_rows = monitoring_settings().audit_export_max_rows
    record_independent_event(
        action=AuditAction.AUDIT_EXPORTED,
        resource_type=ResourceType.AUDIT_LOG,
        description="Exported audit report as CSV",
        metadata={"filters": _filters_metadata(filters), "max_rows": max_rows},
    )
    filename = f"audit-report-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.csv"
    return StreamingResponse(
        export_audit_csv(db, filters, max_rows),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/audit-logs/{audit_id}")
def get_audit_log(
    audit_id: str,
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    row = db.get(AuditLog, audit_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Audit record not found")
    record_independent_event(
        action=AuditAction.AUDIT_RECORD_VIEWED,
        resource_type=ResourceType.AUDIT_LOG,
        resource_id=audit_id,
        subject_user_id=row.user_id,
        description=f"Viewed audit record for {row.action}",
    )
    return {"data": serialize_audit(row, detail=True, directory=user_directory(db, [row]))}


@router.get("/login-history")
def get_login_history(
    filters: AuditFilters = Depends(audit_filters),
    page: Page = Depends(audit_page),
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    if filters.action:
        if filters.action not in {action.value for action in LOGIN_HISTORY_ACTIONS}:
            raise HTTPException(status_code=400, detail="Unsupported login history action")
    else:
        filters.actions = LOGIN_HISTORY_ACTIONS
    return list_audit_logs(db, filters, page)


@router.get("/users/{target_user_id}/activity")
def get_user_activity(
    target_user_id: str,
    filters: AuditFilters = Depends(audit_filters),
    page: Page = Depends(audit_page),
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    filters.user_id = None
    filters.involving_user_id = target_user_id
    filters.linked_user_ids = linked_user_ids(db, target_user_id)
    result = list_audit_logs(db, filters, page)
    if page.page == 1:
        record_independent_event(
            action=AuditAction.AUDIT_USER_HISTORY_VIEWED,
            resource_type=ResourceType.USER,
            resource_id=target_user_id,
            subject_user_id=target_user_id,
            description="Viewed user activity history",
        )
    return result


@router.get("/active-users")
def get_active_users(
    presence: Optional[Literal["online", "away", "offline"]] = None,
    platform: Optional[str] = Query(default=None, max_length=20),
    source: Optional[Literal["mobile", "admin", "api"]] = None,
    user_role: Optional[Literal["admin", "member", "user"]] = None,
    search: Optional[str] = Query(default=None, max_length=200),
    page: Page = Depends(session_page),
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    filters = SessionFilters(
        active_only=True,
        presence=presence,
        platform=platform,
        source=source,
        user_role=user_role,
        search=search,
    )
    return list_sessions(db, filters, page)


@router.get("/sessions")
def get_sessions(
    user_id: Optional[str] = Query(default=None, max_length=200),
    status: Optional[Literal["active", "logged_out", "expired"]] = None,
    presence: Optional[Presence] = None,
    platform: Optional[str] = Query(default=None, max_length=20),
    source: Optional[Literal["mobile", "admin", "api"]] = None,
    user_role: Optional[Literal["admin", "member", "user"]] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    search: Optional[str] = Query(default=None, max_length=200),
    page: Page = Depends(session_page),
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    filters = SessionFilters(
        user_id=user_id,
        status=status,
        presence=presence,
        platform=platform,
        source=source,
        user_role=user_role,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )
    return list_sessions(db, filters, page)


@router.get("/system-logs")
def get_system_logs(
    level: Optional[list[Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]]] = Query(default=None),
    logger_name: Optional[str] = Query(default=None, alias="logger", max_length=200),
    event: Optional[str] = Query(default=None, max_length=120),
    request_id: Optional[str] = Query(default=None, max_length=64),
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    search: Optional[str] = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
    order: SortOrder = "desc",
    _admin: dict = Depends(require_audit_reader),
    db: Session = Depends(get_db),
):
    filters = SystemLogFilters(
        levels=level,
        logger=logger_name,
        event=event,
        request_id=request_id,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )
    return list_system_logs(db, filters, Page(page=page, limit=limit, order=order))
