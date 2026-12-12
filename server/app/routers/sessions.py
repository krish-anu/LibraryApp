"""Application session registration, heartbeat and logout.

Every endpoint derives the user from the verified access token; session IDs
supplied in the path are only honoured when they belong to that user.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, identity_subject, verify_access_token
from app.core.monitoring_config import monitoring_settings
from app.core.request_context import get_request_context
from app.models.monitoring import UserSession
from app.pydantic_schemas.monitoring import (
    HeartbeatResponse,
    SessionEndResponse,
    SessionRegisterRequest,
    SessionRegisterResponse,
    SessionView,
)
from app.services.audit import (
    AuditAction,
    ResourceType,
    actor_from_identity,
    bind_request_identity,
    record_independent_event,
)
from app.services.sessions import (
    SessionEnded,
    SessionNotFound,
    end_session,
    heartbeat,
    presence_for,
    register_session,
    serialize_session,
)


router = APIRouter(prefix="/sessions", tags=["sessions"])


def _identity(identity: dict = Depends(verify_access_token)) -> dict:
    bind_request_identity(identity)
    identity_subject(identity)  # 403 when the token has no subject
    return identity


def _session_not_found(db: Session, session_id: str, operation: str) -> HTTPException:
    """404 for unknown *and* foreign sessions; foreign access is audited."""

    db.rollback()
    owned_by_other = (
        db.query(UserSession.id).filter(UserSession.id == session_id).first() is not None
    )
    if owned_by_other:
        record_independent_event(
            rate_limited=True,
            action=AuditAction.ACCESS_DENIED,
            resource_type=ResourceType.SESSION,
            resource_id=session_id,
            description=f"Attempted {operation} on another user's session",
            status="failure",
            failure_reason="Session belongs to a different user",
            metadata={"operation": operation},
        )
    return HTTPException(status_code=404, detail="Session not found")


@router.post("", response_model=SessionRegisterResponse)
def register_application_session(
    payload: SessionRegisterRequest,
    identity: dict = Depends(_identity),
    db: Session = Depends(get_db),
):
    context = get_request_context()
    actor = actor_from_identity(identity)
    app_source = payload.app_source or (context.app_source if context else "api")
    platform = payload.platform or (context.platform if context else None)
    attempts = 0
    while True:
        try:
            result = register_session(
                db,
                identity=identity,
                actor=actor,
                client_session_id=payload.client_session_id,
                app_source=app_source,
                platform=platform,
                device_name=payload.device_name,
                device_model=payload.device_model,
                os_version=payload.os_version,
                app_version=payload.app_version,
                reason=payload.reason,
            )
            db.commit()
            break
        except IntegrityError:
            # A concurrent registration for the same key won the race; the
            # retry resolves to that row through ON CONFLICT.
            db.rollback()
            attempts += 1
            if attempts > 2:
                raise HTTPException(status_code=409, detail="Session registration conflict")
    settings = monitoring_settings()
    db.refresh(result.session)
    return SessionRegisterResponse(
        session=SessionView(**serialize_session(result.session, settings)),
        created=result.created,
        heartbeat_interval_seconds=settings.heartbeat_interval_seconds,
        presence_online_seconds=settings.presence_online_seconds,
        presence_away_seconds=settings.presence_away_seconds,
    )


@router.post("/{session_id}/heartbeat", response_model=HeartbeatResponse)
def session_heartbeat(
    session_id: str,
    identity: dict = Depends(_identity),
    db: Session = Depends(get_db),
):
    try:
        session = heartbeat(
            db,
            session_id=session_id,
            user_id=identity_subject(identity),
            actor=actor_from_identity(identity),
        )
        db.commit()
    except SessionNotFound as exc:
        raise _session_not_found(db, session_id, "heartbeat") from exc
    except SessionEnded as exc:
        # Commit the lazy expiry (and its audit record) before telling the
        # client to register a new session.
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=f"Session is {exc.status}; register a new session",
        ) from exc
    settings = monitoring_settings()
    return HeartbeatResponse(
        session_id=session.id,
        status=session.status,
        presence=presence_for(session, settings),
        last_seen_at=session.last_seen_at,
        expires_at=session.expires_at,
        next_heartbeat_seconds=settings.heartbeat_interval_seconds,
    )


@router.post("/{session_id}/logout", response_model=SessionEndResponse)
def logout_application_session(
    session_id: str,
    identity: dict = Depends(_identity),
    db: Session = Depends(get_db),
):
    try:
        session, changed = end_session(
            db,
            session_id=session_id,
            user_id=identity_subject(identity),
            actor=actor_from_identity(identity),
        )
        db.commit()
    except SessionNotFound as exc:
        raise _session_not_found(db, session_id, "logout") from exc
    return SessionEndResponse(session_id=session.id, status=session.status, ended=changed)


@router.get("/me", response_model=list[SessionView])
def list_my_sessions(
    include_ended: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    identity: dict = Depends(_identity),
    db: Session = Depends(get_db),
):
    query = db.query(UserSession).filter(UserSession.user_id == identity_subject(identity))
    if not include_ended:
        query = query.filter(UserSession.status == "active")
    rows = query.order_by(UserSession.last_seen_at.desc()).limit(limit).all()
    settings = monitoring_settings()
    return [SessionView(**serialize_session(row, settings)) for row in rows]
