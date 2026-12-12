from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.dependencies import get_db, require_admin_scope, require_scope
from app.core.request_context import declare_audit_intent
from app.services.audit import AuditAction, ResourceType, record_event
from ..models import category
from ..pydantic_schemas import category as category_schema

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=List[category_schema.Category])
def get_categories(
    _identity: dict = Depends(require_scope("categories_read")),
    db: Session = Depends(get_db),
):
    return db.query(category.Category).all()


@router.post("", response_model=category_schema.Category, status_code=201)
def create_category(
    data: category_schema.CategoryCreate,
    _admin: dict = Depends(require_admin_scope("categories_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(AuditAction.CATEGORY_CREATED, ResourceType.CATEGORY)
    existing = (
        db.query(category.Category).filter(category.Category.name == data.name).first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Category already exists")

    new_category = category.Category(
        id=f"cat_{data.name.lower().replace(' ', '_')}",
        name=data.name,
        image_url=data.image_url or None,
    )
    db.add(new_category)
    record_event(
        db,
        action=AuditAction.CATEGORY_CREATED,
        resource_type=ResourceType.CATEGORY,
        resource_id=new_category.id,
        description=f'Created category "{new_category.name}"',
        new_values={"name": new_category.name, "image_url": new_category.image_url},
    )
    db.commit()
    db.refresh(new_category)
    return new_category


@router.get("/{category_id}", response_model=category_schema.Category)
def get_category(
    category_id: str,
    _identity: dict = Depends(require_scope("categories_read")),
    db: Session = Depends(get_db),
):
    cat = (
        db.query(category.Category).filter(category.Category.id == category_id).first()
    )
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    return cat


@router.put("/{category_id}", response_model=category_schema.Category)
def update_category(
    category_id: str,
    data: category_schema.CategoryCreate,
    _admin: dict = Depends(require_admin_scope("categories_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(AuditAction.CATEGORY_UPDATED, ResourceType.CATEGORY, category_id)
    cat = (
        db.query(category.Category).filter(category.Category.id == category_id).first()
    )
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")

    previous = {"name": cat.name, "image_url": cat.image_url}
    cat.name = data.name
    cat.image_url = data.image_url or None
    record_event(
        db,
        action=AuditAction.CATEGORY_UPDATED,
        resource_type=ResourceType.CATEGORY,
        resource_id=category_id,
        description=f'Updated category "{cat.name}"',
        previous_values=previous,
        new_values={"name": cat.name, "image_url": cat.image_url},
    )
    db.commit()
    db.refresh(cat)
    return cat


@router.delete("/{category_id}", status_code=204)
def delete_category(
    category_id: str,
    _admin: dict = Depends(require_admin_scope("categories_manage")),
    db: Session = Depends(get_db),
):
    declare_audit_intent(AuditAction.CATEGORY_DELETED, ResourceType.CATEGORY, category_id)
    cat = (
        db.query(category.Category).filter(category.Category.id == category_id).first()
    )
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    record_event(
        db,
        action=AuditAction.CATEGORY_DELETED,
        resource_type=ResourceType.CATEGORY,
        resource_id=category_id,
        description=f'Deleted category "{cat.name}"',
        previous_values={"name": cat.name, "image_url": cat.image_url},
    )
    db.delete(cat)
    db.commit()
    return None
