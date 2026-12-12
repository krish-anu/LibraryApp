"""Redaction and sanitisation helpers shared by logs and audit records.

Follows the OWASP Logging Cheat Sheet: secrets are never written, user
controlled text is neutralised against log injection (CR/LF and other control
characters), and values are truncated so a single record cannot grow without
bound.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Iterable, Mapping


REDACTED = "[REDACTED]"
MAX_STRING_LENGTH = 1000
MAX_COLLECTION_ITEMS = 50
MAX_DEPTH = 5

# Any key containing one of these fragments (case-insensitive, ignoring
# separators) is replaced with ``[REDACTED]`` regardless of its value.
_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "apikey",
    "privatekey",
    "credential",
    "session_sig",
    "sessionsig",
    "cardnumber",
    "cvv",
    "cvc",
    "iban",
    "codeverifier",
)
# Exact key names that are sensitive but too short to match as fragments.
_SENSITIVE_EXACT_KEYS = {"pin", "pan", "otp", "code", "jwt", "sig", "signature", "auth"}

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f  ]")
_NEWLINES = re.compile(r"[\r\n]+")
# Bearer tokens / JWTs that may appear inside free text (e.g. exception text).
_BEARER_PATTERN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*")
_JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_CARD_PATTERN = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_KEY_VALUE_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|secret|token|api[_-]?key|client_secret)\b(\s*[=:]\s*)([^\s&,;]+)"
)


def _normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    normalized = _normalize_key(key)
    if normalized in _SENSITIVE_EXACT_KEYS:
        return True
    return any(fragment in normalized for fragment in _SENSITIVE_KEY_FRAGMENTS)


def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        number = int(char)
        if index % 2 == 1:
            number *= 2
            if number > 9:
                number -= 9
        total += number
    return total % 10 == 0


def _redact_card(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    # Only Luhn-valid 13-19 digit sequences are treated as card numbers so
    # ISBNs, phone numbers and identifiers are not destroyed.
    if 13 <= len(digits) <= 19 and _luhn_valid(digits):
        return REDACTED
    return match.group(0)


def redact_secrets_in_text(value: Any) -> str:
    """Remove credentials from multi-line text such as stack traces."""

    text = "" if value is None else str(value)
    text = _BEARER_PATTERN.sub("Bearer " + REDACTED, text)
    text = _JWT_PATTERN.sub(REDACTED, text)
    text = _KEY_VALUE_SECRET_PATTERN.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    return _CARD_PATTERN.sub(_redact_card, text)


def sanitize_text(value: Any, max_length: int = MAX_STRING_LENGTH) -> str:
    """Neutralise a user-controlled string for safe inclusion in a log line."""

    text = redact_secrets_in_text(value)
    text = _NEWLINES.sub(" ", text)
    text = _CONTROL_CHARS.sub("", text)
    if len(text) > max_length:
        text = text[: max_length - 1] + "…"
    return text


def to_jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(value))} bytes>"
    return value


def redact(value: Any, *, depth: int = 0) -> Any:
    """Recursively redact sensitive keys and sanitise strings."""

    if depth > MAX_DEPTH:
        return "[TRUNCATED]"
    value = to_jsonable(value)
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= MAX_COLLECTION_ITEMS:
                result["_truncated"] = True
                break
            safe_key = sanitize_text(key, 100)
            result[safe_key] = REDACTED if is_sensitive_key(key) else redact(item, depth=depth + 1)
        return result
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)[:MAX_COLLECTION_ITEMS]
        return [redact(item, depth=depth + 1) for item in items]
    if isinstance(value, str):
        return sanitize_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return sanitize_text(value)


def snapshot(obj: Any, fields: Iterable[str]) -> dict[str, Any]:
    """Capture an allowlisted set of attributes from a model instance."""

    data: dict[str, Any] = {}
    for name in fields:
        if is_sensitive_key(name):
            continue
        if isinstance(obj, Mapping):
            raw = obj.get(name)
        else:
            raw = getattr(obj, name, None)
        data[name] = redact(raw)
    return data


def diff(previous: Mapping[str, Any], updated: Mapping[str, Any]) -> tuple[dict, dict]:
    """Return only the keys whose values changed between two snapshots."""

    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for key in sorted(set(previous) | set(updated)):
        old = previous.get(key)
        new = updated.get(key)
        if old != new:
            before[key] = old
            after[key] = new
    return before, after


def mask_email(value: Any) -> str | None:
    """Mask an e-mail address so failed-login reports avoid full PII."""

    text = sanitize_text(value, 254).strip().lower()
    if not text:
        return None
    if "@" not in text:
        return text[:1] + "***"
    local, _, domain = text.partition("@")
    return f"{local[:1]}***@{domain}"
