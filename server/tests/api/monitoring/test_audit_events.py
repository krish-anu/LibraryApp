"""Business operations produce consistent, sanitised audit records."""

from datetime import date, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.book import Book
from app.models.loan import Loan
from app.models.monitoring import AuditLog

BOOK_PAYLOAD = {
    "title": "Domain-Driven Design",
    "author": "Eric Evans",
    "category": "Software",
    "description": "Tackling complexity",
    "rating": 4.5,
    "publication_year": 2003,
    "copies_owned": 3,
    "image": "https://example.com/ddd.jpg",
    "language": "English",
    "pages": 560,
    "rating_count": 10,
}


def test_book_create_update_delete_are_audited(client, act_as, db_session, audit_rows):
    act_as("admin-1", admin=True, name="Ada")
    created = client.post("/books", json=BOOK_PAYLOAD, headers={"X-Request-ID": "req-book-create-1"})
    assert created.status_code == 201
    book_id = created.json()["id"]

    (create_event,) = audit_rows("book.created")
    assert create_event.status == "success"
    assert create_event.user_id == "admin-1"
    assert create_event.user_role == "admin"
    assert create_event.actor_name == "Ada"
    assert create_event.resource_type == "book"
    assert create_event.resource_id == book_id
    assert create_event.request_id == "req-book-create-1"
    assert create_event.new_values["title"] == "Domain-Driven Design"
    assert create_event.new_values["author"] == "Eric Evans"
    assert create_event.occurred_at.tzinfo is not None

    updated = client.put(f"/books/{book_id}", json={**BOOK_PAYLOAD, "copies_owned": 5, "title": "DDD"})
    assert updated.status_code == 200
    (update_event,) = audit_rows("book.updated")
    assert update_event.previous_values == {"copies_owned": 3, "title": "Domain-Driven Design"}
    assert update_event.new_values == {"copies_owned": 5, "title": "DDD"}
    assert update_event.metadata_json["changed_fields"] == ["copies_owned", "title"]

    assert client.delete(f"/books/{book_id}").status_code == 204
    (delete_event,) = audit_rows("book.deleted")
    assert delete_event.previous_values["title"] == "DDD"
    # History survives deletion of the resource.
    assert db_session.get(Book, book_id) is None
    assert len(audit_rows(resource_id=book_id)) == 3


def test_reservation_create_and_cancel_are_audited(client, act_as, seed_member, seed_book, audit_rows):
    seed_member("member-1")
    seed_book("book-1", copies=0, title="Popular")
    act_as("member-1")

    created = client.post("/reservations", json={"book_id": "book-1", "member_id": "member-1"})
    assert created.status_code == 201
    reservation_id = created.json()["id"]
    (event,) = audit_rows("reservation.created")
    assert event.resource_id == reservation_id
    assert event.subject_user_id == "member-1"
    assert event.new_values["status"] == "pending"

    assert client.delete(f"/reservations/{reservation_id}").status_code == 200
    (cancel,) = audit_rows("reservation.cancelled")
    assert cancel.previous_values == {"status": "pending"}
    assert cancel.new_values == {"status": "cancelled"}


def test_borrow_return_and_renew_are_audited(client, act_as, seed_member, seed_book, db_session, audit_rows):
    seed_member("member-1")
    seed_book("book-1", copies=2)
    act_as("member-1")

    borrowed = client.post("/loans/borrow", params={"book_id": "book-1", "member_id": "member-1"})
    assert borrowed.status_code == 200
    loan_id = borrowed.json()["id"]
    (borrow_event,) = audit_rows("loan.borrowed")
    assert borrow_event.resource_id == loan_id
    assert borrow_event.subject_user_id == "member-1"
    assert borrow_event.new_values["copies_remaining"] == 1

    assert client.post(f"/loans/renew/{loan_id}").status_code == 200
    (renew_event,) = audit_rows("loan.renewed")
    assert renew_event.previous_values["renewal_count"] == 0
    assert renew_event.new_values["renewal_count"] == 1

    act_as("admin-1", admin=True)
    returned = client.post(f"/loans/return/{loan_id}", json={"returned_by": "Front desk"})
    assert returned.status_code == 200
    (return_event,) = audit_rows("loan.returned")
    assert return_event.user_id == "admin-1"
    assert return_event.subject_user_id == "member-1"
    assert return_event.new_values["returned_by"] == "Front desk"


def test_overdue_return_audits_automatic_fine(client, act_as, seed_member, seed_book, db_session, audit_rows):
    seed_member("member-1")
    seed_book("book-1", copies=0)
    db_session.add(
        Loan(
            id="loan-late",
            book_id="book-1",
            member_id="member-1",
            loan_date=date.today() - timedelta(days=40),
            returned_date=date.today() - timedelta(days=20),
            status="active",
        )
    )
    db_session.commit()
    act_as("admin-1", admin=True)

    assert client.post("/loans/return/loan-late").json()["fine_created"] is True
    (fine_event,) = audit_rows("fine.auto_assessed")
    assert fine_event.subject_user_id == "member-1"
    assert fine_event.new_values["status"] == "unpaid"


def test_failed_business_operation_is_recorded_separately(client, act_as, seed_member, seed_book, db_session, audit_rows):
    seed_member("member-1")
    seed_book("book-1", copies=0)
    act_as("member-1")

    response = client.post("/loans/borrow", params={"book_id": "book-1", "member_id": "member-1"})

    assert response.status_code == 400
    (failure,) = audit_rows("loan.borrowed")
    assert failure.status == "failure"
    assert failure.failure_reason == "No copies available"
    assert failure.subject_user_id == "member-1"
    assert failure.metadata_json["http_status"] == 400
    assert db_session.query(Loan).count() == 0


def test_rollback_leaves_no_success_audit(client, act_as, db_session, audit_rows, monkeypatch):
    act_as("admin-1", admin=True)
    original_commit = db_session.commit
    calls = {"n": 0}

    def failing_commit():
        calls["n"] += 1
        # The audit row and the book are in the same transaction: fail it.
        if any(isinstance(obj, AuditLog) for obj in db_session.new):
            raise IntegrityError("INSERT", {}, Exception("simulated constraint failure"))
        return original_commit()

    monkeypatch.setattr(db_session, "commit", failing_commit)
    response = client.post("/books", json=BOOK_PAYLOAD)
    monkeypatch.setattr(db_session, "commit", original_commit)

    assert response.status_code == 409
    assert calls["n"] >= 1
    db_session.rollback()
    assert db_session.query(Book).count() == 0
    events = audit_rows("book.created")
    assert [event.status for event in events] == ["failure"]
    assert events[0].failure_reason == "Book data conflicts with an existing record"


def test_admin_settings_and_fine_actions_are_audited(client, act_as, seed_member, db_session, audit_rows):
    seed_member("member-1")
    act_as("admin-1", admin=True)
    response = client.patch("/settings", json={"loan_period_days": 21, "max_renewals": 3})
    assert response.status_code == 200
    (settings_event,) = audit_rows("settings.updated")
    assert settings_event.new_values == {"loan_period_days": 21, "max_renewals": 3}
    assert settings_event.previous_values == {"loan_period_days": 14, "max_renewals": 1}

    fine = client.post(
        "/fines",
        json={"member_id": "member-1", "fine_amount": 5, "reason": "Damaged cover", "fine_date": str(date.today())},
    )
    assert fine.status_code == 201, fine.text
    fine_id = fine.json()["data"]["id"]
    assert audit_rows("fine.created")[0].subject_user_id == "member-1"

    assert client.put(f"/fines/{fine_id}", json={"status": "waived"}).status_code == 200
    (waive,) = audit_rows("fine.waived")
    assert waive.previous_values["status"] == "unpaid"
    assert waive.new_values["status"] == "waived"


def test_profile_update_and_user_admin_actions(client, act_as, seed_member, audit_rows):
    seed_member("member-1")
    act_as("member-1")
    assert client.put("/users/member-1", json={"phone": "0711111111"}).status_code == 200
    (profile,) = audit_rows("user.profile_updated")
    assert profile.previous_values == {"phone": "0771234567"}
    assert profile.new_values == {"phone": "0711111111"}

    act_as("admin-1", admin=True)
    created = client.post("/users", json={"name": "New Member", "email": "new@example.com"})
    assert created.status_code == 201
    new_id = created.json()["id"]
    assert audit_rows("user.created")[0].resource_id == new_id
    assert client.delete(f"/users/{new_id}").status_code == 200
    (deleted,) = audit_rows("user.deleted")
    assert deleted.previous_values["email"] == "new@example.com"


def test_access_denied_is_audited_for_authenticated_user(client, act_as, audit_rows):
    act_as("member-1")
    response = client.post("/books", json=BOOK_PAYLOAD)

    assert response.status_code == 403
    (denied,) = audit_rows("security.access_denied")
    assert denied.user_id == "member-1"
    assert denied.status == "failure"
    assert denied.metadata_json["route"] == "/books"
    assert denied.metadata_json["attempted_action"] is None
    assert audit_rows("book.created") == []


def test_cross_member_access_is_audited(client, act_as, seed_member, audit_rows):
    seed_member("member-1")
    seed_member("member-2", email="m2@example.com")
    act_as("member-2")

    assert client.put("/users/member-1", json={"phone": "0700000000"}).status_code == 403
    (denied,) = audit_rows("security.access_denied")
    assert denied.user_id == "member-2"
    assert denied.metadata_json["attempted_action"] == "user.updated"


def test_audit_values_are_redacted_and_sanitised(db_session):
    from app.services.audit import AuditAction, ResourceType, record_event

    row = record_event(
        db_session,
        action=AuditAction.USER_UPDATED,
        resource_type=ResourceType.USER,
        resource_id="u-1",
        description="Updated\r\nFAKE LOG LINE level=CRITICAL",
        new_values={"password": "S3cret!", "access_token": "abc", "name": "Bob"},
        metadata={"Authorization": "Bearer eyJhbGciOi.eyJzdWIiOi.signature", "card": "4111 1111 1111 1111"},
    )
    db_session.commit()

    assert "\n" not in row.description and "\r" not in row.description
    assert row.new_values == {"password": "[REDACTED]", "access_token": "[REDACTED]", "name": "Bob"}
    assert row.metadata_json["Authorization"] == "[REDACTED]"
    assert row.metadata_json["card"] == "[REDACTED]"


def test_request_id_header_is_echoed_and_sanitised(client, act_as):
    act_as("member-1")
    good = client.get("/sessions/me", headers={"X-Request-ID": "abc-123-correlation"})
    assert good.headers["X-Request-ID"] == "abc-123-correlation"
    bad = client.get("/sessions/me", headers={"X-Request-ID": "x\r\nInjected: 1"})
    assert bad.headers["X-Request-ID"] != "x\r\nInjected: 1"
    assert len(bad.headers["X-Request-ID"]) == 32


@pytest.mark.parametrize("statement", ["UPDATE audit_logs SET action = 'x'", "DELETE FROM audit_logs"])
def test_audit_records_are_immutable_in_database(db_session, statement):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    from app.services.audit import AuditAction, ResourceType, record_event

    record_event(db_session, action=AuditAction.BOOK_CREATED, resource_type=ResourceType.BOOK)
    db_session.commit()
    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(text(statement))
    db_session.rollback()
    assert db_session.query(AuditLog).count() == 1


def test_audit_records_are_immutable_through_orm(db_session):
    from app.services.audit import AuditAction, ResourceType, record_event

    row = record_event(db_session, action=AuditAction.BOOK_CREATED, resource_type=ResourceType.BOOK)
    db_session.commit()
    row.description = "tampered"
    with pytest.raises(PermissionError):
        db_session.flush()
    db_session.rollback()
    with pytest.raises(PermissionError):
        db_session.delete(row)
        db_session.flush()
    db_session.rollback()


def test_truncate_is_blocked(db_session):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(text("TRUNCATE audit_logs"))
    db_session.rollback()

