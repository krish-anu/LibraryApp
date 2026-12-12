"""Session registration, heartbeat, presence, expiry and logout."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.models.monitoring import UserSession
from app.services.sessions import presence_for
from app.services.monitoring.maintenance import run_maintenance


def _register(client, client_session_id=None, platform="android", reason="login", **extra):
    payload = {
        "client_session_id": client_session_id or str(uuid4()),
        "platform": platform,
        "app_source": "mobile",
        "device_model": "Pixel 8",
        "os_version": "Android 15",
        "app_version": "1.0.0",
        "reason": reason,
        **extra,
    }
    return client.post("/sessions", json=payload)


def _session_count(db_session, **filters):
    db_session.expire_all()
    query = select(func.count(UserSession.id))
    for key, value in filters.items():
        query = query.where(getattr(UserSession, key) == value)
    return db_session.execute(query).scalar_one()


def _age_session(db_session, session_id, *, seconds=0, expire=False):
    values = {"last_seen_at": datetime.now(timezone.utc) - timedelta(seconds=seconds)}
    if expire:
        values["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.execute(update(UserSession).where(UserSession.id == session_id).values(**values))
    db_session.commit()


def test_register_session_records_login_once(client, act_as, db_session, audit_rows):
    act_as("member-1")
    response = _register(client)

    assert response.status_code == 200
    body = response.json()
    assert body["created"] is True
    assert body["session"]["user_id"] == "member-1"
    assert body["session"]["status"] == "active"
    assert body["session"]["presence"] == "online"
    assert body["heartbeat_interval_seconds"] == 60
    logins = audit_rows("auth.login")
    assert len(logins) == 1
    assert logins[0].user_id == "member-1"
    assert logins[0].session_id == body["session"]["id"]
    assert logins[0].platform == "android"
    assert logins[0].source == "mobile"


def test_session_user_comes_from_token_not_payload(client, act_as, db_session):
    act_as("member-1")
    response = _register(client, user_id="someone-else", sub="someone-else")

    assert response.status_code == 200
    assert response.json()["session"]["user_id"] == "member-1"
    assert _session_count(db_session, user_id="someone-else") == 0


def test_token_refresh_and_restart_reuse_the_same_session(client, act_as, db_session, audit_rows):
    act_as("member-1")
    key = str(uuid4())
    first = _register(client, key).json()
    # New access token (refresh) / app restart: same client session key.
    act_as("member-1")
    second = _register(client, key, reason="restore").json()

    assert second["created"] is False
    assert second["session"]["id"] == first["session"]["id"]
    assert _session_count(db_session, user_id="member-1") == 1
    assert len(audit_rows("auth.login")) == 1
    assert audit_rows("session.restored") == []


def test_multiple_devices_get_independent_sessions(client, act_as, db_session):
    act_as("member-1")
    phone = _register(client, platform="android").json()["session"]
    tablet = _register(client, platform="ios").json()["session"]
    web = _register(client, platform="web").json()["session"]

    assert len({phone["id"], tablet["id"], web["id"]}) == 3
    assert _session_count(db_session, user_id="member-1", status="active") == 3


def test_logout_on_one_device_keeps_other_sessions(client, act_as, db_session, audit_rows):
    act_as("member-1")
    phone = _register(client, platform="android").json()["session"]
    tablet = _register(client, platform="ios").json()["session"]

    response = client.post(f"/sessions/{phone['id']}/logout")
    assert response.status_code == 200
    assert response.json() == {"session_id": phone["id"], "status": "logged_out", "ended": True}

    db_session.expire_all()
    assert db_session.get(UserSession, phone["id"]).status == "logged_out"
    assert db_session.get(UserSession, tablet["id"]).status == "active"
    logouts = audit_rows("auth.logout")
    assert len(logouts) == 1 and logouts[0].session_id == phone["id"]

    # Logging out twice is idempotent and does not duplicate the audit trail.
    again = client.post(f"/sessions/{phone['id']}/logout")
    assert again.status_code == 200 and again.json()["ended"] is False
    assert len(audit_rows("auth.logout")) == 1

    # A heartbeat on the logged-out session asks the client to re-register.
    assert client.post(f"/sessions/{phone['id']}/heartbeat").status_code == 410


def test_new_login_after_logout_with_same_key_creates_new_session(client, act_as, db_session):
    act_as("member-1")
    key = str(uuid4())
    first = _register(client, key).json()["session"]
    client.post(f"/sessions/{first['id']}/logout")
    second = _register(client, key).json()

    assert second["created"] is True
    assert second["session"]["id"] != first["id"]


def test_heartbeat_updates_last_seen_and_is_throttled(client, act_as, db_session):
    act_as("member-1")
    session = _register(client).json()["session"]
    _age_session(db_session, session["id"], seconds=90)

    response = client.post(f"/sessions/{session['id']}/heartbeat")
    assert response.status_code == 200
    assert response.json()["presence"] == "online"
    db_session.expire_all()
    row = db_session.get(UserSession, session["id"])
    assert row.heartbeat_count == 1

    # A burst of heartbeats inside the minimum write interval does not write.
    for _ in range(3):
        assert client.post(f"/sessions/{session['id']}/heartbeat").status_code == 200
    db_session.expire_all()
    assert db_session.get(UserSession, session["id"]).heartbeat_count == 1


def test_presence_transitions_online_away_offline(client, act_as, db_session):
    act_as("member-1")
    session_id = _register(client).json()["session"]["id"]

    def presence():
        db_session.expire_all()
        return presence_for(db_session.get(UserSession, session_id))

    assert presence() == "online"
    _age_session(db_session, session_id, seconds=3 * 60)
    assert presence() == "away"
    _age_session(db_session, session_id, seconds=10 * 60)
    # Offline is presence only: the authenticated session is still active.
    assert presence() == "offline"
    assert db_session.get(UserSession, session_id).status == "active"


def test_presence_thresholds_are_configurable(monkeypatch, client, act_as, db_session):
    monkeypatch.setenv("PRESENCE_ONLINE_SECONDS", "30")
    monkeypatch.setenv("PRESENCE_AWAY_SECONDS", "60")
    act_as("member-1")
    session_id = _register(client).json()["session"]["id"]
    _age_session(db_session, session_id, seconds=45)
    db_session.expire_all()
    assert presence_for(db_session.get(UserSession, session_id)) == "away"


def test_app_closed_without_logout_goes_offline_then_expires(client, act_as, db_session, audit_rows):
    act_as("member-1")
    session_id = _register(client).json()["session"]["id"]
    _age_session(db_session, session_id, seconds=3600, expire=True)

    result = run_maintenance(db_session)

    assert result.ran and result.sessions_expired == 1
    db_session.expire_all()
    row = db_session.get(UserSession, session_id)
    assert row.status == "expired" and row.end_reason == "idle_timeout"
    expired = audit_rows("session.expired")
    assert len(expired) == 1 and expired[0].user_id == "member-1"
    assert expired[0].source == "system"
    assert client.post(f"/sessions/{session_id}/heartbeat").status_code == 410


def test_heartbeat_on_expired_session_marks_it_expired(client, act_as, db_session, audit_rows):
    act_as("member-1")
    session_id = _register(client).json()["session"]["id"]
    _age_session(db_session, session_id, seconds=3600, expire=True)

    assert client.post(f"/sessions/{session_id}/heartbeat").status_code == 410
    db_session.expire_all()
    assert db_session.get(UserSession, session_id).status == "expired"
    assert len(audit_rows("session.expired")) == 1


def test_restore_after_expiry_creates_restored_session(client, act_as, db_session, audit_rows):
    act_as("member-1")
    key = str(uuid4())
    first = _register(client, key).json()["session"]
    _age_session(db_session, first["id"], seconds=3600, expire=True)

    second = _register(client, key, reason="restore").json()

    assert second["created"] is True and second["session"]["id"] != first["id"]
    assert len(audit_rows("session.restored")) == 1
    assert len(audit_rows("session.expired")) == 1


def test_cannot_heartbeat_or_logout_another_users_session(client, act_as, db_session, audit_rows):
    act_as("member-1")
    victim = _register(client).json()["session"]["id"]

    act_as("attacker")
    assert client.post(f"/sessions/{victim}/heartbeat").status_code == 404
    assert client.post(f"/sessions/{victim}/logout").status_code == 404
    assert client.post(f"/sessions/{uuid4()}/heartbeat").status_code == 404

    db_session.expire_all()
    assert db_session.get(UserSession, victim).status == "active"
    denied = audit_rows("security.access_denied", user_id="attacker")
    assert len(denied) == 2
    assert {row.resource_id for row in denied} == {victim}


def test_session_endpoints_require_authentication(client):
    assert client.post("/sessions", json={"client_session_id": str(uuid4())}).status_code == 401
    assert client.post(f"/sessions/{uuid4()}/heartbeat").status_code == 401


def test_session_registration_validates_input(client, act_as):
    act_as("member-1")
    assert client.post("/sessions", json={"client_session_id": "short"}).status_code == 422
    assert client.post("/sessions", json={"client_session_id": "bad id\nwith newline"}).status_code == 422


def test_role_change_is_detected_between_sessions(client, act_as, audit_rows):
    act_as("person-1")
    _register(client)
    act_as("person-1", admin=True)
    _register(client, platform="web")

    changes = audit_rows("user.role_changed")
    assert len(changes) == 1
    assert changes[0].previous_values == {"role": "member"}
    assert changes[0].new_values == {"role": "admin"}


def test_list_my_sessions_only_returns_own(client, act_as):
    act_as("member-1")
    _register(client)
    act_as("member-2")
    _register(client)
    _register(client)

    response = client.get("/sessions/me")
    assert response.status_code == 200
    assert {item["user_id"] for item in response.json()} == {"member-2"}
    assert len(response.json()) == 2


def test_concurrent_registrations_with_same_key_create_one_session(app, act_as, db_session):
    act_as("member-1")
    key = str(uuid4())
    # Use the real database session factory (no shared test session) so the
    # requests genuinely run concurrently against PostgreSQL.
    from app.api.dependencies import get_db

    app.dependency_overrides.pop(get_db, None)
    with TestClient(app) as concurrent_client:
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: _register(concurrent_client, key), range(8)))

    assert all(response.status_code == 200 for response in responses)
    assert len({response.json()["session"]["id"] for response in responses}) == 1
    assert sum(response.json()["created"] for response in responses) == 1
    assert _session_count(db_session, user_id="member-1") == 1


def test_concurrent_heartbeats_do_not_race(app, act_as, db_session, monkeypatch):
    monkeypatch.setenv("SESSION_HEARTBEAT_MIN_WRITE_SECONDS", "0")
    act_as("member-1")
    from app.api.dependencies import get_db

    app.dependency_overrides.pop(get_db, None)
    with TestClient(app) as concurrent_client:
        session_id = _register(concurrent_client).json()["session"]["id"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(
                pool.map(
                    lambda _: concurrent_client.post(f"/sessions/{session_id}/heartbeat"),
                    range(16),
                )
            )

    assert all(response.status_code == 200 for response in responses)
    db_session.expire_all()
    # Each heartbeat is one atomic conditional UPDATE: no errors, no
    # duplicated rows, and the counter never exceeds the requests made.
    count = db_session.get(UserSession, session_id).heartbeat_count
    assert 1 <= count <= 16
    assert _session_count(db_session, user_id="member-1") == 1
