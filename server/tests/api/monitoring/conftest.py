from datetime import date

import pytest
from sqlalchemy import select

from app.api.dependencies import verify_access_token
from app.models.book import Book
from app.models.monitoring import AuditLog
from app.models.users import User
from tests.conftest import ALL_TEST_SCOPES


def make_identity(sub: str, *, admin: bool = False, scope: str = ALL_TEST_SCOPES, name: str | None = None):
    identity = {
        "sub": sub,
        "username": sub,
        "email": f"{sub}@example.com",
        "given_name": name or sub.title(),
        "scope": scope,
        "groups": ["admin"] if admin else ["member"],
    }
    return identity


@pytest.fixture
def act_as(app, client):
    """Switch the verified identity for subsequent requests."""

    def _act_as(sub: str, *, admin: bool = False, scope: str = ALL_TEST_SCOPES, name: str | None = None):
        identity = make_identity(sub, admin=admin, scope=scope, name=name)

        async def _verify(authorization: str = None):  # type: ignore[assignment]
            return dict(identity)

        app.dependency_overrides[verify_access_token] = _verify
        return identity

    yield _act_as
    app.dependency_overrides.pop(verify_access_token, None)


@pytest.fixture
def seed_member(db_session):
    def _seed(user_id: str = "member-1", **overrides):
        user = User(
            id=user_id,
            member_id=overrides.pop("member_id", f"M-{user_id}"),
            name=overrides.pop("name", "Member One"),
            email=overrides.pop("email", f"{user_id}@example.com"),
            phone=overrides.pop("phone", "0771234567"),
            address=overrides.pop("address", "Library Street"),
            joined_date=date.today(),
            **overrides,
        )
        db_session.add(user)
        db_session.commit()
        return user

    return _seed


@pytest.fixture
def seed_book(db_session):
    def _seed(book_id: str = "book-1", copies: int = 1, title: str = "Audited Book"):
        book = Book(id=book_id, title=title, copies_owned=copies, rating=0, pages=100)
        db_session.add(book)
        db_session.commit()
        return book

    return _seed


@pytest.fixture
def audit_rows(db_session):
    def _rows(action: str | None = None, **filters):
        db_session.expire_all()
        query = select(AuditLog)
        if action:
            query = query.where(AuditLog.action == action)
        for key, value in filters.items():
            query = query.where(getattr(AuditLog, key) == value)
        return db_session.execute(query.order_by(AuditLog.occurred_at)).scalars().all()

    return _rows
