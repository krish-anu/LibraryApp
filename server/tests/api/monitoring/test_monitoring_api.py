"""Administrator monitoring APIs: authorization, filtering, paging, export."""

import csv
import io
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.models.monitoring import AuditLog, SystemLogEvent
from app.services.audit import Actor, AuditAction, ResourceType, record_event

ADMIN_ENDPOINTS = [
    "/monitoring/overview",
    "/monitoring/audit-logs",
    "/monitoring/audit-logs/export",
    "/monitoring/login-history",
    "/monitoring/active-users",
    "/monitoring/sessions",
    "/monitoring/system-logs",
    "/monitoring/users/member-1/activity",
    "/monitoring/events",
    "/monitoring/config",
]


def _seed_audit(db_session, count=30):
    base = datetime.now(timezone.utc) - timedelta(hours=1)
    for index in range(count):
        row = record_event(
            db_session,
            action=AuditAction.LOAN_BORROWED if index % 2 else AuditAction.BOOK_UPDATED,
            resource_type=ResourceType.LOAN if index % 2 else ResourceType.BOOK,
            resource_id=f"res-{index}",
            description=f"Event number {index}",
            status="failure" if index % 5 == 0 else "success",
            actor=Actor(user_id="member-1" if index % 2 else "admin-1", role="member" if index % 2 else "admin"),
            subject_user_id="member-1" if index % 2 else None,
            platform="android" if index % 2 else "web",
            source="mobile" if index % 2 else "admin",
        )
        row.occurred_at = base + timedelta(minutes=index)
    db_session.commit()


@pytest.mark.parametrize("path", ADMIN_ENDPOINTS)
def test_monitoring_requires_authentication(client, path):
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", ADMIN_ENDPOINTS)
def test_members_cannot_read_monitoring_data(client, act_as, path):
    act_as("member-1")
    assert client.get(path).status_code == 403


def test_admin_without_audit_scope_is_denied(client, act_as):
    act_as("admin-1", admin=True, scope="openid books_read")
    assert client.get("/monitoring/audit-logs").status_code == 403


def test_audit_scope_is_configurable(client, act_as, monkeypatch):
    monkeypatch.setenv("AUDIT_READ_SCOPES", "audit_read")
    act_as("admin-1", admin=True)  # has users_read but not audit_read
    assert client.get("/monitoring/audit-logs").status_code == 403
    act_as("admin-1", admin=True, scope="audit_read")
    assert client.get("/monitoring/audit-logs").status_code == 200


def test_unauthorized_monitoring_access_is_audited(client, act_as, audit_rows):
    act_as("member-1")
    client.get("/monitoring/audit-logs")
    (denied,) = audit_rows("security.access_denied")
    assert denied.user_id == "member-1"
    assert denied.metadata_json["route"] == "/monitoring/audit-logs"


def test_audit_log_pagination_and_sorting(client, act_as, db_session):
    _seed_audit(db_session)
    act_as("admin-1", admin=True)

    page1 = client.get("/monitoring/audit-logs", params={"limit": 10}).json()
    page3 = client.get("/monitoring/audit-logs", params={"limit": 10, "page": 3}).json()
    assert page1["totalCount"] == 30
    assert len(page1["data"]) == 10 and len(page3["data"]) == 10
    assert page1["data"][0]["description"] == "Event number 29"
    assert page3["data"][-1]["description"] == "Event number 0"

    ascending = client.get("/monitoring/audit-logs", params={"limit": 5, "order": "asc"}).json()
    assert ascending["data"][0]["description"] == "Event number 0"
    assert client.get("/monitoring/audit-logs", params={"limit": 500}).status_code == 422
    assert client.get("/monitoring/audit-logs", params={"sort": "description;drop"}).status_code == 422


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"user_id": "admin-1"}, 15),
        ({"user_role": "member"}, 15),
        ({"action": "loan.borrowed"}, 15),
        ({"action": "loan."}, 15),
        ({"resource_type": "book"}, 15),
        ({"resource_id": "res-7"}, 1),
        ({"status": "failure"}, 6),
        ({"platform": "android"}, 15),
        ({"source": "admin"}, 15),
        ({"search": "number 1"}, 11),
    ],
)
def test_audit_log_filters(client, act_as, db_session, params, expected):
    _seed_audit(db_session)
    act_as("admin-1", admin=True)
    response = client.get("/monitoring/audit-logs", params=params)
    assert response.status_code == 200
    assert response.json()["totalCount"] == expected


def test_audit_log_date_range_filter(client, act_as, db_session):
    _seed_audit(db_session)
    act_as("admin-1", admin=True)
    start = datetime.now(timezone.utc) - timedelta(minutes=40)
    response = client.get("/monitoring/audit-logs", params={"date_from": start.isoformat(), "limit": 100})
    descriptions = {item["description"] for item in response.json()["data"]}
    assert "Event number 29" in descriptions and "Event number 0" not in descriptions


def test_search_treats_wildcards_literally(client, act_as, db_session):
    _seed_audit(db_session, count=3)
    act_as("admin-1", admin=True)
    assert client.get("/monitoring/audit-logs", params={"search": "%"}).json()["totalCount"] == 0


def test_audit_detail_returns_changes_and_is_itself_audited(client, act_as, db_session, audit_rows):
    row = record_event(
        db_session,
        action=AuditAction.BOOK_UPDATED,
        resource_type=ResourceType.BOOK,
        resource_id="b1",
        previous_values={"title": "Old"},
        new_values={"title": "New"},
        actor=Actor(user_id="admin-2", role="admin"),
    )
    db_session.commit()
    act_as("admin-1", admin=True)

    response = client.get(f"/monitoring/audit-logs/{row.id}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["previous_values"] == {"title": "Old"}
    assert data["new_values"] == {"title": "New"}
    assert len(audit_rows("audit.record_viewed", user_id="admin-1")) == 1
    assert client.get(f"/monitoring/audit-logs/{uuid4()}").status_code == 404


def test_csv_export_is_audited_and_escapes_formulas(client, act_as, db_session, audit_rows):
    record_event(
        db_session,
        action=AuditAction.BOOK_CREATED,
        resource_type=ResourceType.BOOK,
        description='=HYPERLINK("http://evil")',
        actor=Actor(user_id="admin-2", role="admin"),
    )
    db_session.commit()
    act_as("admin-1", admin=True)

    response = client.get("/monitoring/audit-logs/export", params={"action": "book.created"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert len(rows) == 1
    assert rows[0]["description"].startswith("'=")
    (export_event,) = audit_rows("audit.exported")
    assert export_event.user_id == "admin-1"
    assert export_event.metadata_json["filters"] == {"action": "book.created"}


def test_export_requires_export_scope(client, act_as):
    act_as("admin-1", admin=True, scope="users_read")
    assert client.get("/monitoring/audit-logs/export").status_code == 403


def test_login_history_only_contains_auth_events(client, act_as, db_session):
    _seed_audit(db_session, count=4)
    for action in (AuditAction.LOGIN, AuditAction.LOGIN_FAILED, AuditAction.LOGOUT, AuditAction.SESSION_EXPIRED):
        record_event(db_session, action=action, resource_type=ResourceType.SESSION,
                     actor=Actor(user_id="member-1", role="member"))
    db_session.commit()
    act_as("admin-1", admin=True)

    data = client.get("/monitoring/login-history").json()
    assert data["totalCount"] == 4
    assert client.get("/monitoring/login-history", params={"action": "auth.login_failed"}).json()["totalCount"] == 1
    assert client.get("/monitoring/login-history", params={"action": "book.created"}).status_code == 400


def test_user_activity_includes_actions_by_and_on_user(client, act_as, db_session, audit_rows):
    _seed_audit(db_session, count=6)
    record_event(db_session, action=AuditAction.USER_UPDATED, resource_type=ResourceType.USER,
                 resource_id="member-1", actor=Actor(user_id="admin-9", role="admin"))
    db_session.commit()
    act_as("admin-1", admin=True)

    response = client.get("/monitoring/users/member-1/activity", params={"order": "asc", "limit": 100})
    assert response.status_code == 200
    # 3 seeded member events + 1 admin update of the member.
    assert response.json()["totalCount"] == 4
    assert len(audit_rows("audit.user_history_viewed")) == 1


def test_active_users_and_sessions_views(client, act_as, db_session):
    act_as("member-1", name="Alice")
    client.post("/sessions", json={"client_session_id": str(uuid4()), "platform": "android", "app_source": "mobile"})
    act_as("member-2", name="Bob")
    bob = client.post("/sessions", json={"client_session_id": str(uuid4()), "platform": "ios", "app_source": "mobile"}).json()
    client.post(f"/sessions/{bob['session']['id']}/logout")
    act_as("admin-1", admin=True)

    active = client.get("/monitoring/active-users").json()
    assert active["totalCount"] == 1
    assert active["data"][0]["user_id"] == "member-1"
    assert active["data"][0]["presence"] == "online"
    assert active["data"][0]["user_name"] == "Alice"
    assert client.get("/monitoring/active-users", params={"presence": "offline"}).json()["totalCount"] == 0
    assert client.get("/monitoring/active-users", params={"platform": "android"}).json()["totalCount"] == 1

    everything = client.get("/monitoring/sessions").json()
    assert everything["totalCount"] == 2
    logged_out = client.get("/monitoring/sessions", params={"status": "logged_out"}).json()
    assert [item["user_id"] for item in logged_out["data"]] == ["member-2"]


def test_overview_statistics_reflect_backend_data(client, act_as, db_session):
    act_as("member-1")
    client.post("/sessions", json={"client_session_id": str(uuid4()), "platform": "android"})
    record_event(db_session, action=AuditAction.LOGIN_FAILED, resource_type=ResourceType.AUTH, status="failure")
    record_event(db_session, action=AuditAction.LOAN_BORROWED, resource_type=ResourceType.LOAN,
                 actor=Actor(user_id="member-1", role="member"))
    record_event(db_session, action=AuditAction.BOOK_CREATED, resource_type=ResourceType.BOOK,
                 actor=Actor(user_id="admin-1", role="admin"))
    db_session.add(SystemLogEvent(occurred_at=datetime.now(timezone.utc), level="ERROR", logger="app.test",
                                  message="Database unavailable"))
    db_session.commit()
    act_as("admin-1", admin=True)

    stats = client.get("/monitoring/overview", params={"tz_offset_minutes": -330}).json()
    assert stats["online_users"] == 1
    assert stats["active_sessions"] == 1
    assert stats["sessions_by_platform"] == {"android": 1}
    assert stats["today"]["logins"] == 1
    assert stats["today"]["failed_logins"] == 1
    assert stats["today"]["loans"] == 1
    assert stats["today"]["business_activities"] == 2
    assert stats["today"]["system_errors"] == 1
    assert stats["recent_admin_activity"][0]["action"] == "book.created"
    assert stats["recent_system_errors"][0]["message"] == "Database unavailable"
    assert len(stats["trend"]) == 14
    assert stats["trend"][-1]["logins"] == 1


def test_system_logs_filtering(client, act_as, db_session):
    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            SystemLogEvent(occurred_at=now, level="ERROR", logger="app.http", message="Unhandled exception", exception_type="OperationalError"),
            SystemLogEvent(occurred_at=now, level="WARNING", logger="app.http", message="Authentication failed"),
            SystemLogEvent(occurred_at=now, level="CRITICAL", logger="app.lifecycle", message="Startup failed"),
        ]
    )
    db_session.commit()
    act_as("admin-1", admin=True)

    assert client.get("/monitoring/system-logs").json()["totalCount"] == 3
    errors = client.get("/monitoring/system-logs", params=[("level", "ERROR"), ("level", "CRITICAL")]).json()
    assert errors["totalCount"] == 2
    assert client.get("/monitoring/system-logs", params={"search": "Operational"}).json()["totalCount"] == 1
    assert client.get("/monitoring/system-logs", params={"level": "BOGUS"}).status_code == 422


def test_event_catalog_lists_standard_types(client, act_as):
    act_as("admin-1", admin=True)
    actions = {item["action"] for item in client.get("/monitoring/events").json()["data"]}
    assert {"auth.login", "loan.borrowed", "reservation.cancelled", "settings.updated"} <= actions


def test_large_page_query_uses_bounded_results(client, act_as, db_session):
    _seed_audit(db_session, count=3)
    act_as("admin-1", admin=True)
    response = client.get("/monitoring/audit-logs", params={"page": 99})
    assert response.status_code == 200
    assert response.json()["data"] == [] and response.json()["totalCount"] == 3


def test_audit_log_model_has_no_foreign_keys():
    # Audit history must survive deletion of users and resources.
    assert not AuditLog.__table__.foreign_keys


def test_actor_name_falls_back_to_local_profile(client, act_as, app, seed_member, seed_book, audit_rows, db_session):
    """Mobile access tokens carry no name claims; audits must still name the user."""

    from app.api.dependencies.token import verify_access_token

    seed_member("mobile-1", name="Anusan")
    seed_book()
    nameless = {"sub": "mobile-1", "scope": "favorites_manage favorites_read", "groups": ["member"]}

    async def _verify(authorization: str = None):  # type: ignore[assignment]
        return dict(nameless)

    app.dependency_overrides[verify_access_token] = _verify
    response = client.post("/favorites/mobile-1/book-1")
    assert response.status_code in (200, 201), response.text
    rows = audit_rows(AuditAction.FAVORITE_ADDED.value)
    assert rows and rows[-1].actor_name == "Anusan"

    # Older rows written without a snapshot are resolved from the users table.
    db_session.add(
        AuditLog(
            user_id="mobile-1",
            user_role="member",
            actor_name=None,
            action="loan.borrowed",
            resource_type="loan",
            description="legacy row",
            status="success",
            source="mobile",
        )
    )
    db_session.commit()
    act_as("admin-1", admin=True)
    data = client.get("/monitoring/audit-logs", params={"search": "legacy row"}).json()["data"]
    assert data[0]["actor_name"] is None
    assert data[0]["user_name"] == "Anusan"
    assert data[0]["user_email"] == "mobile-1@example.com"
