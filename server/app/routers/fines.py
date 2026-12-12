from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_db,
    identity_subject,
    require_admin_scope,
    require_scope,
    require_subject_or_admin,
)
from app.core.request_context import declare_audit_intent
from app.services.audit import AuditAction, ResourceType, record_event
from ..models.book import Book
from ..models.fine import Fine
from ..models.fine_payment import FinePayment
from ..models.loan import Loan
from ..models.users import User
from ..pydantic_schemas.fine import FineCreate, FineUpdate

router = APIRouter(prefix="/fines", tags=["fines"])


def _serialize_fine(db: Session, fine: Fine) -> dict[str, Any]:
    user = db.query(User).filter(User.id == fine.member_id).first()
    loan = db.query(Loan).filter(Loan.id == fine.loan_id).first() if fine.loan_id else None
    book = db.query(Book).filter(Book.id == loan.book_id).first() if loan else None
    payments = (
        db.query(FinePayment)
        .filter(FinePayment.fine_id == fine.id)
        .order_by(FinePayment.created_at.desc(), FinePayment.payment_date.desc())
        .all()
    )
    total_paid = sum(
        (Decimal(str(payment.payment_amount or 0)) for payment in payments),
        Decimal(0),
    )
    latest = payments[0] if payments else None
    user_total_due = float(
        db.query(func.coalesce(func.sum(Fine.fine_amount), 0))
        .filter(
            Fine.member_id == fine.member_id,
            func.lower(func.coalesce(Fine.status, "unpaid")) == "unpaid",
        )
        .scalar()
        or 0
    )
    remaining = Decimal(str(fine.fine_amount or 0))

    return {
        "id": str(fine.id),
        "member_id": fine.member_id,
        "loan_id": fine.loan_id,
        "fine_date": fine.fine_date,
        "fine_amount": float(remaining),
        "status": fine.status or "unpaid",
        "reason": fine.reason,
        "due_date": fine.due_date,
        "paid_at": fine.paid_at,
        "payment_method": fine.payment_method,
        "created_at": fine.created_at,
        "updated_at": fine.updated_at,
        "user_name": user.name if user else None,
        "user_email": user.email if user else None,
        "book_title": book.title if book else None,
        "payment_date": latest.payment_date if latest else None,
        "payment_amount": float(latest.payment_amount or 0) if latest else 0,
        "payment_handled_by": latest.handled_by if latest else None,
        "payment_notes": latest.notes if latest else None,
        "total_paid": float(total_paid),
        "payment_count": len(payments),
        "total_fine_amount": float(remaining + total_paid),
        "user_total_due": user_total_due,
    }


def _find_fine(db: Session, fine_id: str, *, for_update: bool = False) -> Fine:
    query = db.query(Fine).filter(Fine.id == fine_id)
    if for_update:
        query = query.with_for_update()
    fine = query.first()
    if not fine:
        raise HTTPException(status_code=404, detail="Fine not found")
    return fine


def _fine_summary(db: Session, member_id: str) -> dict[str, Any]:
    unpaid_filter = func.lower(func.coalesce(Fine.status, "unpaid")) == "unpaid"
    total_due = (
        db.query(func.coalesce(func.sum(Fine.fine_amount), 0))
        .filter(Fine.member_id == member_id, unpaid_filter)
        .scalar()
        or 0
    )
    unpaid_count = (
        db.query(func.count(Fine.id))
        .filter(Fine.member_id == member_id, unpaid_filter)
        .scalar()
        or 0
    )
    return {
        "member_id": member_id,
        "total_due": float(total_due),
        "unpaid_count": int(unpaid_count),
    }


@router.get("")
def list_fines(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    search: str = "",
    status: str = "",
    _admin: dict = Depends(require_admin_scope("fines_read")),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Fine)
        .outerjoin(User, User.id == Fine.member_id)
        .outerjoin(Loan, Loan.id == Fine.loan_id)
        .outerjoin(Book, Book.id == Loan.book_id)
    )
    if status.strip():
        query = query.filter(func.lower(Fine.status) == status.strip().lower())
    if search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Fine.id.ilike(pattern),
                Fine.member_id.ilike(pattern),
                Fine.loan_id.ilike(pattern),
                Fine.reason.ilike(pattern),
                User.name.ilike(pattern),
                User.email.ilike(pattern),
                Book.title.ilike(pattern),
            )
        )

    total = query.count()
    rows = (
        query.order_by(Fine.created_at.desc(), Fine.fine_date.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return {
        "data": [_serialize_fine(db, fine) for fine in rows],
        "totalCount": total,
        "pagination": {"page": page, "limit": limit, "total": total},
    }


@router.get("/member/{member_id}/summary")
def get_member_fine_summary(
    member_id: str,
    identity: dict = Depends(require_scope("fines_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, member_id)
    return _fine_summary(db, member_id)


@router.get("/member/{member_id}")
def list_member_fines(
    member_id: str,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    status: str = "",
    identity: dict = Depends(require_scope("fines_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, member_id)
    query = db.query(Fine).filter(Fine.member_id == member_id)
    if status.strip():
        query = query.filter(func.lower(Fine.status) == status.strip().lower())

    total = query.count()
    rows = (
        query.order_by(Fine.created_at.desc(), Fine.fine_date.desc())
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    summary = _fine_summary(db, member_id)
    return {
        "data": [_serialize_fine(db, fine) for fine in rows],
        "totalCount": total,
        "pagination": {"page": page, "limit": limit, "total": total},
        **summary,
    }


@router.post("", status_code=201)
def create_fine(
    payload: FineCreate,
    _admin: dict = Depends(require_admin_scope("fines_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(
        AuditAction.FINE_CREATED, ResourceType.FINE, subject_user_id=payload.member_id
    )
    if not db.query(User).filter(User.id == payload.member_id).first():
        raise HTTPException(status_code=404, detail="Member not found")
    if payload.loan_id:
        loan = db.query(Loan).filter(Loan.id == payload.loan_id).first()
        if not loan:
            raise HTTPException(status_code=404, detail="Loan not found")
        if loan.member_id != payload.member_id:
            raise HTTPException(status_code=400, detail="Loan does not belong to member")

    now = datetime.utcnow()
    fine = Fine(
        id=str(uuid4()),
        member_id=payload.member_id,
        loan_id=payload.loan_id,
        fine_date=payload.fine_date,
        fine_amount=payload.fine_amount,
        status="unpaid",
        reason=payload.reason.strip() or "Manual fine",
        due_date=payload.due_date,
        created_at=now,
        updated_at=now,
    )
    db.add(fine)
    record_event(
        db,
        action=AuditAction.FINE_CREATED,
        resource_type=ResourceType.FINE,
        resource_id=fine.id,
        subject_user_id=fine.member_id,
        description=f"Issued fine of {fine.fine_amount}",
        new_values={
            "fine_amount": fine.fine_amount,
            "loan_id": fine.loan_id,
            "reason": fine.reason,
            "due_date": fine.due_date,
            "status": "unpaid",
        },
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(fine)
    return {"data": _serialize_fine(db, fine)}


@router.get("/{fine_id}")
def get_fine(
    fine_id: str,
    identity: dict = Depends(require_scope("fines_read")),
    db: Session = Depends(get_db),
):
    fine = _find_fine(db, fine_id)
    require_subject_or_admin(identity, str(fine.member_id or ""))
    return {"data": _serialize_fine(db, fine)}


@router.put("/{fine_id}")
def update_fine(
    fine_id: str,
    payload: FineUpdate,
    admin: dict = Depends(require_admin_scope("fines_manage")),
    db: Session = Depends(get_db),
):
    intended = (
        AuditAction.FINE_PAYMENT_RECORDED
        if payload.payment_amount is not None
        else AuditAction.FINE_WAIVED
        if (payload.status or "").strip().lower() == "waived"
        else AuditAction.FINE_STATUS_CHANGED
    )
    declare_audit_intent(intended, ResourceType.FINE, fine_id)
    if payload.status is not None and payload.payment_amount is not None:
        raise HTTPException(
            status_code=400, detail="Choose either a status change or a payment"
        )
    fine = _find_fine(db, fine_id, for_update=True)
    now = datetime.utcnow()
    before = {
        "status": str(fine.status or "unpaid").lower(),
        "fine_amount": fine.fine_amount,
    }

    if payload.status is not None:
        normalized_status = payload.status.strip().lower()
        if normalized_status not in {"unpaid", "paid", "waived"}:
            raise HTTPException(status_code=400, detail="Invalid fine status")
        current_status = str(fine.status or "unpaid").lower()
        if current_status in {"paid", "waived"} and normalized_status != current_status:
            raise HTTPException(status_code=409, detail="Closed fines cannot be reopened")
        if normalized_status == "paid":
            raise HTTPException(
                status_code=400,
                detail="Record the payment amount instead of manually marking a fine paid",
            )
        fine.status = normalized_status
        fine.updated_at = now
        if normalized_status in {"paid", "waived"}:
            fine.fine_amount = 0
            fine.paid_at = now if normalized_status == "paid" else None

    payment_result = None
    if payload.payment_amount is not None:
        if (fine.status or "unpaid").lower() in {"paid", "waived"}:
            raise HTTPException(status_code=409, detail="This fine is already closed")
        current_due = Decimal(str(fine.fine_amount or 0)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        amount = payload.payment_amount
        if amount > current_due:
            raise HTTPException(
                status_code=400,
                detail=f"Payment exceeds the current due amount of {current_due}",
            )

        remaining = (current_due - amount).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        payment = FinePayment(
            id=str(uuid4()),
            fine_id=fine.id,
            member_id=fine.member_id,
            payment_date=date.today(),
            payment_amount=amount,
            payment_method=payload.payment_method or "physical",
            handled_by=identity_subject(admin),
            notes=payload.notes,
            created_at=now,
        )
        db.add(payment)
        fine.fine_amount = remaining
        fine.payment_method = payment.payment_method
        fine.updated_at = now
        if remaining == 0:
            fine.status = "paid"
            fine.paid_at = now
        payment_result = {
            "appliedAmount": float(amount),
            "remainingAmount": float(remaining),
        }

    after = {"status": str(fine.status or "unpaid").lower(), "fine_amount": fine.fine_amount}
    if payment_result is not None:
        record_event(
            db,
            action=AuditAction.FINE_PAYMENT_RECORDED,
            resource_type=ResourceType.FINE,
            resource_id=fine.id,
            subject_user_id=fine.member_id,
            description=f"Recorded payment of {payment_result['appliedAmount']:.2f}",
            previous_values=before,
            new_values=after,
            metadata={
                "applied_amount": payment_result["appliedAmount"],
                "payment_method": fine.payment_method,
            },
        )
    elif before != after:
        record_event(
            db,
            action=intended,
            resource_type=ResourceType.FINE,
            resource_id=fine.id,
            subject_user_id=fine.member_id,
            description=(
                "Waived fine" if after["status"] == "waived" else f"Changed fine status to {after['status']}"
            ),
            previous_values=before,
            new_values=after,
        )

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(fine)
    response: dict[str, Any] = {"data": _serialize_fine(db, fine)}
    if payment_result is not None:
        response["payment"] = payment_result
    return response


@router.delete("/{fine_id}")
def delete_fine(
    fine_id: str,
    _admin: dict = Depends(require_admin_scope("fines_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(AuditAction.FINE_DELETED, ResourceType.FINE, fine_id)
    fine = _find_fine(db, fine_id, for_update=True)
    record_event(
        db,
        action=AuditAction.FINE_DELETED,
        resource_type=ResourceType.FINE,
        resource_id=fine.id,
        subject_user_id=fine.member_id,
        description="Deleted fine",
        previous_values={
            "status": fine.status,
            "fine_amount": fine.fine_amount,
            "reason": fine.reason,
            "loan_id": fine.loan_id,
        },
    )
    db.query(FinePayment).filter(FinePayment.fine_id == fine.id).delete(
        synchronize_session=False
    )
    db.delete(fine)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"success": True}
