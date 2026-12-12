from datetime import date, datetime
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_db,
    require_admin_scope,
    require_scope,
    require_subject_or_admin,
)
from app.api.dependencies import identity_is_admin
from app.core.redaction import diff, snapshot
from app.core.request_context import declare_audit_intent
from app.services.accounts import ORIGIN_ADMIN, generate_member_id
from app.services.audit import AuditAction, ResourceType, record_event
from app.services.images import image_response, validate_image_body
from app.models.fine import Fine as FineModel
from app.models.loan import Loan as LoanModel
from app.models.reservation import Reservation as ReservationModel
from app.models.users import User as UserModel
from app.pydantic_schemas import user as user_schema

router = APIRouter(prefix="/users", tags=["users"])

# Profile fields captured in audit records (never passwords or image bytes).
USER_AUDIT_FIELDS = ("member_id", "name", "email", "phone", "address", "profile_image")


def _user_to_response(user: UserModel) -> user_schema.User:
    profile_image = (
        f"/users/{user.id}/profile-image"
        if user.profile_image_blob is not None
        else user.profile_image
    )
    return user_schema.User(
        id=user.id,
        member_id=user.member_id,
        name=user.name,
        email=user.email,
        phone=user.phone,
        address=user.address,
        profile_image=profile_image,
        joined_date=user.joined_date,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


@router.get("")
def list_users(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    search: str = "",
    _admin: dict = Depends(require_admin_scope("users_read")),
    db: Session = Depends(get_db),
):
    query = db.query(UserModel)
    term = search.strip()
    if term:
        pattern = f"%{term}%"
        query = query.filter(
            or_(
                UserModel.name.ilike(pattern),
                UserModel.email.ilike(pattern),
                UserModel.member_id.ilike(pattern),
            )
        )

    total = query.count()
    rows = (
        query.order_by(UserModel.created_at.desc(), UserModel.name.asc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return {"data": [_user_to_response(row) for row in rows], "totalCount": total}


@router.post("", response_model=user_schema.User, status_code=201)
def create_user(
    payload: user_schema.UserAdminCreate,
    _admin: dict = Depends(require_admin_scope("users_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(AuditAction.USER_CREATED, ResourceType.USER)
    email = payload.email.strip().lower()
    if db.query(UserModel).filter(func.lower(UserModel.email) == email).first():
        raise HTTPException(status_code=409, detail="A user with this email already exists")

    now = datetime.utcnow()
    user = UserModel(
        id=str(uuid4()),
        member_id=generate_member_id(db),
        account_origin=ORIGIN_ADMIN,
        name=payload.name.strip(),
        email=email,
        phone=payload.phone,
        address=payload.address,
        joined_date=date.today(),
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    record_event(
        db,
        action=AuditAction.USER_CREATED,
        resource_type=ResourceType.USER,
        resource_id=user.id,
        subject_user_id=user.id,
        description=f"Created member {user.member_id}",
        new_values=snapshot(user, USER_AUDIT_FIELDS),
    )
    db.commit()
    db.refresh(user)
    return _user_to_response(user)


@router.get("/{user_id}/profile-image")
def get_profile_image(user_id: str, db: Session = Depends(get_db)):
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.profile_image_blob is None:
        raise HTTPException(status_code=404, detail="Profile image not found")
    return image_response(user.profile_image_blob, user.profile_image_mime_type)


@router.put("/{user_id}/profile-image", response_model=user_schema.User)
async def upload_profile_image(
    user_id: str,
    body: bytes = Body(...),
    content_type: str | None = Header(default=None),
    identity: dict = Depends(require_scope("users_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(
        AuditAction.PROFILE_IMAGE_UPDATED, ResourceType.USER, user_id, subject_user_id=user_id
    )
    require_subject_or_admin(identity, user_id)
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    body, mime_type = validate_image_body(body, content_type)
    record_event(
        db,
        action=AuditAction.PROFILE_IMAGE_UPDATED,
        resource_type=ResourceType.USER,
        resource_id=user_id,
        subject_user_id=user_id,
        description="Uploaded profile image",
        new_values={"image_mime_type": mime_type, "image_bytes": len(body)},
    )
    user.profile_image_blob = body
    user.profile_image_mime_type = mime_type
    user.profile_image = f"/users/{user_id}/profile-image"
    user.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(user)
    return _user_to_response(user)


@router.delete("/{user_id}/profile-image", response_model=user_schema.User)
def delete_profile_image(
    user_id: str,
    identity: dict = Depends(require_scope("users_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(
        AuditAction.PROFILE_IMAGE_DELETED, ResourceType.USER, user_id, subject_user_id=user_id
    )
    require_subject_or_admin(identity, user_id)
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    record_event(
        db,
        action=AuditAction.PROFILE_IMAGE_DELETED,
        resource_type=ResourceType.USER,
        resource_id=user_id,
        subject_user_id=user_id,
        description="Removed profile image",
    )
    user.profile_image_blob = None
    user.profile_image_mime_type = None
    if str(user.profile_image or "") == f"/users/{user_id}/profile-image":
        user.profile_image = None
    user.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(user)
    return _user_to_response(user)


@router.get("/{user_id}", response_model=user_schema.User)
def get_user(
    user_id: str,
    identity: dict = Depends(require_scope("users_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, user_id)
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return _user_to_response(user)


@router.get("/by-member/{member_id}", response_model=user_schema.User)
def get_user_by_member(
    member_id: str,
    identity: dict = Depends(require_scope("users_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, member_id)
    user = db.query(UserModel).filter(UserModel.member_id == member_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return _user_to_response(user)


@router.put("/{user_id}", response_model=user_schema.User)
def update_user(
    user_id: str,
    user_update: user_schema.UserUpdate,
    identity: dict = Depends(require_scope("users_manage")),
    db: Session = Depends(get_db),
):
    is_self = str(identity.get("sub") or "") == user_id and not identity_is_admin(identity)
    action = AuditAction.PROFILE_UPDATED if is_self else AuditAction.USER_UPDATED
    declare_audit_intent(action, ResourceType.USER, user_id, subject_user_id=user_id)
    require_subject_or_admin(identity, user_id)
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    before = snapshot(user, USER_AUDIT_FIELDS)
    update_data = user_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        if value is not None:
            setattr(user, key, value)

    previous, updated = diff(before, snapshot(user, USER_AUDIT_FIELDS))
    if updated:
        record_event(
            db,
            action=action,
            resource_type=ResourceType.USER,
            resource_id=user_id,
            subject_user_id=user_id,
            description=(
                "Updated own profile" if is_self else f"Updated member {user.member_id or user_id}"
            ),
            previous_values=previous,
            new_values=updated,
            metadata={"changed_fields": sorted(updated)},
        )
    db.commit()
    db.refresh(user)
    return _user_to_response(user)


@router.delete("/{user_id}")
def delete_user(
    user_id: str,
    _admin: dict = Depends(require_admin_scope("users_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(
        AuditAction.USER_DELETED, ResourceType.USER, user_id, subject_user_id=user_id
    )
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    has_activity = any(
        (
            db.query(model.id).filter(model.member_id == user_id).first()
            is not None
        )
        for model in (LoanModel, ReservationModel, FineModel)
    )
    if has_activity:
        raise HTTPException(
            status_code=409,
            detail="Users with loan, reservation, or fine history cannot be deleted",
        )

    record_event(
        db,
        action=AuditAction.USER_DELETED,
        resource_type=ResourceType.USER,
        resource_id=user_id,
        subject_user_id=user_id,
        description=f"Deleted member {user.member_id or user_id}",
        previous_values=snapshot(user, USER_AUDIT_FIELDS),
    )
    db.delete(user)
    db.commit()
    return {"success": True}


@router.get("/{user_id}/stats", response_model=user_schema.ProfileStats)
def get_user_stats(
    user_id: str,
    identity: dict = Depends(require_scope("users_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, user_id)
    user = db.query(UserModel).filter(UserModel.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    total_borrows = (
        db.query(func.count(LoanModel.id))
        .filter(LoanModel.member_id == user_id)
        .scalar()
        or 0
    )

    active_loans = (
        db.query(func.count(LoanModel.id))
        .filter(
            LoanModel.member_id == user_id,
            func.lower(func.coalesce(LoanModel.status, "active")) == "active",
        )
        .scalar()
        or 0
    )

    books_read = (
        db.query(func.count(LoanModel.id))
        .filter(
            LoanModel.member_id == user_id,
            func.lower(func.coalesce(LoanModel.status, "active")) == "returned",
        )
        .scalar()
        or 0
    )

    total_fines = (
        db.query(func.coalesce(func.sum(FineModel.fine_amount), 0))
        .filter(
            FineModel.member_id == user_id,
            func.lower(func.coalesce(FineModel.status, "unpaid")) == "unpaid",
        )
        .scalar()
        or 0.0
    )

    active_reservations = (
        db.query(func.count(ReservationModel.id))
        .filter(
            ReservationModel.member_id == user_id,
            func.lower(
                func.coalesce(ReservationModel.status, "pending")
            ).in_(("pending", "ready")),
        )
        .scalar()
        or 0
    )

    return user_schema.ProfileStats(
        total_borrows=total_borrows,
        books_read=books_read,
        total_fines=float(total_fines),
        active_loans=active_loans,
        active_reservations=active_reservations,
    )
