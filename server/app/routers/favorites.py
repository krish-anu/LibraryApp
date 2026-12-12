from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, require_scope, require_subject_or_admin
from app.core.request_context import declare_audit_intent
from app.services.audit import AuditAction, ResourceType, record_event
from ..models.book import Book
from ..models.interactions import Interaction
from ..pydantic_schemas import book as book_schema
from .books import _book_to_response

router = APIRouter(prefix="/favorites", tags=["favorites"])


@router.get("/{member_id}", response_model=List[book_schema.Book])
def get_favorites(
    member_id: str,
    identity: dict = Depends(require_scope("favorites_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, member_id)
    favorites = (
        db.query(Interaction)
        .filter(
            Interaction.user_id == member_id, Interaction.interaction_type == "like"
        )
        .all()
    )

    book_ids = [favorite.book_id for favorite in favorites]
    books = db.query(Book).filter(Book.id.in_(book_ids)).all() if book_ids else []
    return [_book_to_response(book) for book in books]


@router.get("/{member_id}/ids")
def get_favorite_ids(
    member_id: str,
    identity: dict = Depends(require_scope("favorites_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, member_id)
    favorites = (
        db.query(Interaction)
        .filter(
            Interaction.user_id == member_id, Interaction.interaction_type == "like"
        )
        .all()
    )

    return {"book_ids": [favorite.book_id for favorite in favorites]}


@router.post("/{member_id}/{book_id}")
def add_favorite(
    member_id: str,
    book_id: str,
    identity: dict = Depends(require_scope("favorites_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(
        AuditAction.FAVORITE_ADDED, ResourceType.FAVORITE, book_id, subject_user_id=member_id
    )
    require_subject_or_admin(identity, member_id)
    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    existing = (
        db.query(Interaction)
        .filter(
            Interaction.user_id == member_id,
            Interaction.book_id == book_id,
            Interaction.interaction_type == "like",
        )
        .first()
    )

    if existing:
        return {"message": "Book already in favorites", "is_favorite": True}

    interaction = Interaction(
        user_id=member_id,
        book_id=book_id,
        interaction_type="like",
        created_at=datetime.now(timezone.utc),
    )
    db.add(interaction)
    record_event(
        db,
        action=AuditAction.FAVORITE_ADDED,
        resource_type=ResourceType.FAVORITE,
        resource_id=book_id,
        subject_user_id=member_id,
        description=f'Added "{book.title}" to favourites',
    )
    db.commit()

    return {"message": "Book added to favorites", "is_favorite": True}


@router.delete("/{member_id}/{book_id}")
def remove_favorite(
    member_id: str,
    book_id: str,
    identity: dict = Depends(require_scope("favorites_manage")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, member_id)
    favorite = (
        db.query(Interaction)
        .filter(
            Interaction.user_id == member_id,
            Interaction.book_id == book_id,
            Interaction.interaction_type == "like",
        )
        .first()
    )

    if not favorite:
        return {"message": "Book not in favorites", "is_favorite": False}

    record_event(
        db,
        action=AuditAction.FAVORITE_REMOVED,
        resource_type=ResourceType.FAVORITE,
        resource_id=book_id,
        subject_user_id=member_id,
        description="Removed a book from favourites",
    )
    db.delete(favorite)
    db.commit()

    return {"message": "Book removed from favorites", "is_favorite": False}


@router.get("/{member_id}/{book_id}/check")
def check_favorite(
    member_id: str,
    book_id: str,
    identity: dict = Depends(require_scope("favorites_read")),
    db: Session = Depends(get_db),
):
    require_subject_or_admin(identity, member_id)
    favorite = (
        db.query(Interaction)
        .filter(
            Interaction.user_id == member_id,
            Interaction.book_id == book_id,
            Interaction.interaction_type == "like",
        )
        .first()
    )

    return {"is_favorite": favorite is not None}
