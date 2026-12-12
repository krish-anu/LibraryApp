import json
import logging

from app.core.logging_config import DatabaseLogHandler, JsonFormatter, RequestContextFilter
from app.core.redaction import diff, mask_email, redact, sanitize_text, snapshot
from app.core.request_context import (
    RequestContext,
    normalize_app_source,
    normalize_platform,
    normalize_request_id,
    reset_request_context,
    set_request_context,
)


def _record(message="hello", level=logging.INFO, **extra):
    record = logging.LogRecord("app.test", level, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_sensitive_keys_are_redacted_recursively():
    payload = {
        "password": "x",
        "refresh_token": "y",
        "Authorization": "Bearer abc",
        "nested": {"client_secret": "z", "api_key": "k", "cookie": "c", "name": "ok"},
        "items": [{"cvv": "123"}],
    }
    result = redact(payload)
    assert result["password"] == "[REDACTED]"
    assert result["refresh_token"] == "[REDACTED]"
    assert result["Authorization"] == "[REDACTED]"
    assert result["nested"] == {
        "client_secret": "[REDACTED]",
        "api_key": "[REDACTED]",
        "cookie": "[REDACTED]",
        "name": "ok",
    }
    assert result["items"] == [{"cvv": "[REDACTED]"}]


def test_secrets_inside_free_text_are_removed():
    text = sanitize_text(
        "call failed Authorization: Bearer abc.def.ghi password=hunter2 card 4111111111111111"
    )
    assert "abc.def.ghi" not in text
    assert "hunter2" not in text
    assert "4111111111111111" not in text


def test_non_card_numbers_are_kept():
    assert "9780134685991" in sanitize_text("ISBN 9780134685991")  # fails Luhn
    assert "0771234567" in sanitize_text("phone 0771234567")


def test_log_injection_is_neutralised():
    text = sanitize_text("user\r\n2026-01-01 CRITICAL admin logged in\x1b[31m")
    assert "\n" not in text and "\r" not in text and "\x1b" not in text


def test_long_values_are_truncated():
    assert len(sanitize_text("a" * 5000)) == 1000


def test_snapshot_uses_allowlist_and_skips_sensitive_fields():
    class Obj:
        name = "Bob"
        password = "x"
        email = "b@example.com"

    assert snapshot(Obj(), ("name", "password", "email")) == {"name": "Bob", "email": "b@example.com"}


def test_diff_returns_only_changed_fields():
    assert diff({"a": 1, "b": 2}, {"a": 1, "b": 3}) == ({"b": 2}, {"b": 3})


def test_mask_email():
    assert mask_email("Jane.Doe@Example.com") == "j***@example.com"
    assert mask_email("") is None


def test_header_normalisation_allowlists():
    assert normalize_app_source("ADMIN") == "admin"
    assert normalize_app_source("system") == "api"  # clients cannot claim system
    assert normalize_app_source("<script>") == "api"
    assert normalize_platform("Android") == "android"
    assert normalize_platform("toaster") == "unknown"
    assert normalize_request_id("valid-request-id-1") == "valid-request-id-1"
    assert normalize_request_id("bad\nid") != "bad\nid"


def test_json_formatter_emits_structured_redacted_record():
    context = RequestContext(request_id="req-12345678", user_id="user-1")
    token = set_request_context(context)
    try:
        record = _record("login for %s", args=None, access_token="secret-value", route="/x")
        record.args = ("bob\nINJECTED",)
        RequestContextFilter().filter(record)
        output = JsonFormatter().format(record)
    finally:
        reset_request_context(token)
    payload = json.loads(output)
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["request_id"] == "req-12345678"
    assert payload["user_id"] == "user-1"
    assert payload["access_token"] == "[REDACTED]"
    assert "\n" not in payload["message"]
    assert payload["timestamp"].endswith("+00:00")


def test_json_formatter_includes_redacted_exception():
    try:
        raise RuntimeError("token=abcdef failure")
    except RuntimeError:
        import sys

        record = _record("boom", level=logging.ERROR)
        record.exc_info = sys.exc_info()
    payload = json.loads(JsonFormatter().format(record))
    assert payload["exception"]["type"] == "RuntimeError"
    assert "abcdef" not in payload["exception"]["message"]
    assert "abcdef" not in payload["exception"]["stack"]


def test_database_handler_rate_limits_and_skips_flagged_records():
    handler = DatabaseLogHandler(max_per_minute=2)
    handler.emit(_record("a", logging.WARNING))
    handler.emit(_record("b", logging.WARNING, skip_db_log=True))
    handler.emit(_record("c", logging.WARNING))
    handler.emit(_record("d", logging.WARNING))
    rows = handler._drain()
    assert [row["message"] for row in rows] == ["a", "c"]


def test_database_handler_row_excludes_raw_exception_text():
    try:
        raise ValueError("password=hunter2 in SQL")
    except ValueError:
        import sys

        record = _record("Database write failed", logging.ERROR, status_code=500, route="/books")
        record.exc_info = sys.exc_info()
    row = DatabaseLogHandler().to_row(record)
    assert row["message"] == "Database write failed"
    assert row["exception_type"] == "ValueError"
    assert row["status_code"] == 500
    assert row["path"] == "/books"
    assert "hunter2" not in json.dumps(row, default=str)
