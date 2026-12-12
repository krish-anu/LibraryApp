"""Member numbers and linking admin-created records on first sign-in."""

import re
from datetime import date
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.db.accounts_schema import ACCOUNT_MIGRATION_STATEMENTS
from app.models.book import Book
from app.models.interactions import Interaction
from app.models.loan import Loan
from app.models.monitoring import AuditLog
from app.models.notification import DeviceToken
from app.models.users import User

MEMBER_NUMBER = re.compile(r"^M[0-9A-F]{8}$")


def _identity(sub="asg-sub-1", email="jane@x.com", verified=True, **extra):
    identity = {
        "sub": sub,
        "email": email,
        "given_name": "Jane",
        "family_name": "Doe",
        "groups": ["member"],
        "scope": "openid",
    }
    if verified is not None:
        identity["email_verified"] = verified
    identity.update(extra)
    return identity


def _first_login(client, identity):
    async def _verify(_authorization):
        return dict(identity)

    with patch("app.routers.auth.verify_access_token", _verify), patch(
        "app.routers.auth.ASGARDEO_BASE_URL", "https://api.asgardeo.io/t/test"
    ):
        return client.post("/auth/login", json={"access_token": "opaque-token"})


def _admin_created_member(db, *, user_id="legacy-uuid", email="Jane@X.com", member_id="M00ABCDEF"):
    user = User(
        id=user_id,
        member_id=member_id,
        account_origin="admin",
        name="Jane (desk)",
        email=email,
        phone="0771234567",
        address="Library Street",
        joined_date=date(2024, 1, 2),
    )
    db.add(user)
    db.commit()
    return user


def _users_with_email(db, email):
    return db.query(User).filter(User.email.ilike(email)).all()


def test_new_member_gets_short_member_number(client, db_session):
    response = _first_login(client, _identity(email="new@x.com"))
    assert response.status_code == 200, response.text
    user = db_session.get(User, "asg-sub-1")
    assert MEMBER_NUMBER.match(user.member_id)
    assert user.member_id != user.id
    assert user.account_origin == "identity_provider"
    assert response.json()["user"]["member_id"] == user.member_id


def test_admin_created_member_is_linked_on_first_sign_in(client, db_session):
    _admin_created_member(db_session)
    db_session.add(Book(id="book-1", title="Linked Book", copies_owned=2))
    db_session.commit()
    db_session.add_all(
        [
            Loan(id="loan-1", book_id="book-1", member_id="legacy-uuid", loan_date=date.today(), status="active"),
            Interaction(user_id="legacy-uuid", book_id="book-1", interaction_type="like"),
            DeviceToken(user_id="legacy-uuid", token="fcm-token-1", platform="android"),
        ]
    )
    db_session.commit()

    response = _first_login(client, _identity())
    assert response.status_code == 200, response.text
    db_session.expire_all()

    users = _users_with_email(db_session, "jane@x.com")
    assert [u.id for u in users] == ["asg-sub-1"], "no duplicate record"
    linked = users[0]
    assert linked.member_id == "M00ABCDEF", "keeps the library card number"
    assert linked.account_origin == "identity_provider"
    assert linked.name == "Jane (desk)", "admin-entered details are kept"
    assert linked.joined_date == date(2024, 1, 2)
    assert db_session.get(User, "legacy-uuid") is None

    assert db_session.get(Loan, "loan-1").member_id == "asg-sub-1"
    assert db_session.query(Interaction).one().user_id == "asg-sub-1"
    assert db_session.query(DeviceToken).one().user_id == "asg-sub-1"

    event = db_session.query(AuditLog).filter(AuditLog.action == "user.account_linked").one()
    assert event.previous_values == {"user_id": "legacy-uuid"}
    assert event.metadata_json["moved_records"]["loans"] == 1

    # Signing in again is a no-op.
    assert _first_login(client, _identity()).json()["created"] is False
    assert len(_users_with_email(db_session, "jane@x.com")) == 1


@pytest.mark.parametrize("verified", [False, None])
def test_unverified_email_is_not_linked(client, db_session, verified):
    _admin_created_member(db_session)
    response = _first_login(client, _identity(verified=verified))
    assert response.status_code == 200
    db_session.expire_all()
    ids = sorted(u.id for u in _users_with_email(db_session, "jane@x.com"))
    assert ids == ["asg-sub-1", "legacy-uuid"], "the record is left untouched"


def test_trusted_mode_links_without_verified_claim(client, db_session, monkeypatch):
    monkeypatch.setenv("ACCOUNT_LINK_BY_EMAIL", "trusted")
    _admin_created_member(db_session)
    assert _first_login(client, _identity(verified=None)).status_code == 200
    db_session.expire_all()
    assert [u.id for u in _users_with_email(db_session, "jane@x.com")] == ["asg-sub-1"]


def test_linking_can_be_disabled(client, db_session, monkeypatch):
    monkeypatch.setenv("ACCOUNT_LINK_BY_EMAIL", "off")
    _admin_created_member(db_session)
    _first_login(client, _identity())
    db_session.expire_all()
    assert len(_users_with_email(db_session, "jane@x.com")) == 2


def test_record_owned_by_another_sign_in_account_is_never_taken_over(client, db_session):
    db_session.add(
        User(id="other-sub", member_id="M11111111", account_origin="identity_provider", email="jane@x.com")
    )
    db_session.commit()
    _first_login(client, _identity())
    db_session.expire_all()
    assert db_session.get(User, "other-sub") is not None
    assert db_session.get(User, "asg-sub-1") is not None


def test_ambiguous_email_is_not_linked(client, db_session):
    _admin_created_member(db_session, user_id="a", member_id="M0000000A")
    _admin_created_member(db_session, user_id="b", member_id="M0000000B")
    _first_login(client, _identity())
    db_session.expire_all()
    assert {u.id for u in _users_with_email(db_session, "jane@x.com")} == {"a", "b", "asg-sub-1"}


def test_admin_created_member_gets_origin_and_short_number(client, app, db_session):
    from app.api.dependencies.token import verify_access_token

    async def _admin(authorization: str = None):  # type: ignore[assignment]
        return {"sub": "admin-1", "groups": ["admin"], "scope": "users_manage users_read"}

    app.dependency_overrides[verify_access_token] = _admin
    try:
        response = client.post(
            "/users", json={"name": "Desk Member", "email": "desk@x.com", "phone": "0771234567"}
        )
    finally:
        app.dependency_overrides.pop(verify_access_token, None)
    assert response.status_code == 201, response.text
    user = db_session.get(User, response.json()["id"])
    assert MEMBER_NUMBER.match(user.member_id)
    assert user.account_origin == "admin"


def test_migration_backfills_origin_and_member_numbers(db_session):
    db_session.add_all(
        [
            User(id="sub-legacy", member_id="sub-legacy", email="a@x.com"),
            User(id="desk-legacy", member_id="M22222222", email="b@x.com"),
            User(id="no-number", member_id=None, email="c@x.com"),
        ]
    )
    db_session.commit()

    connection = db_session.connection()
    for _ in range(2):  # idempotent
        for statement in ACCOUNT_MIGRATION_STATEMENTS:
            connection.exec_driver_sql(statement)
    db_session.commit()
    db_session.expire_all()

    provisioned = db_session.get(User, "sub-legacy")
    assert provisioned.account_origin == "identity_provider"
    assert MEMBER_NUMBER.match(provisioned.member_id)
    desk = db_session.get(User, "desk-legacy")
    assert desk.account_origin == "admin" and desk.member_id == "M22222222"
    assert MEMBER_NUMBER.match(db_session.get(User, "no-number").member_id)
    assert db_session.execute(
        text("SELECT 1 FROM pg_indexes WHERE indexname = 'ux_users_member_id'")
    ).scalar() == 1
