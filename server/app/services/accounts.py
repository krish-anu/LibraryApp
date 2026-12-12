"""Member numbers and linking of admin-created records to sign-in accounts.

The users table is keyed by the identity provider subject (``users.id ==
sub``) for every member who has signed in. Members created by an admin get a
random UUID instead, because they have no Asgardeo account yet. When such a
person later signs up and signs in for the first time, their existing record
(loans, fines, reservations, ...) is *moved* under their subject instead of a
second, empty record being created.

Safety rules for linking:

* Only records created in the admin portal (``account_origin = 'admin'``)
  can be linked. A record that already belongs to another sign-in account is
  never taken over.
* The email must match exactly one such record (case-insensitive).
* By default the identity provider must assert ``email_verified``. Otherwise
  anyone could register with someone else's email and take over their
  library record. ``ACCOUNT_LINK_BY_EMAIL`` controls this.
"""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass
from typing import Any, Mapping

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.users import User

logger = logging.getLogger("app.accounts")

ORIGIN_ADMIN = "admin"
ORIGIN_IDENTITY_PROVIDER = "identity_provider"

LINK_MODE_VERIFIED = "verified"
LINK_MODE_TRUSTED = "trusted"
LINK_MODE_OFF = "off"


def account_link_mode() -> str:
    """``verified`` (default): link only when ``email_verified`` is true.
    ``trusted``: link on email match even without the claim. Use this only if
    Asgardeo requires email confirmation before an account can sign in.
    ``off``: never link."""

    mode = os.getenv("ACCOUNT_LINK_BY_EMAIL", LINK_MODE_VERIFIED).strip().lower()
    if mode not in (LINK_MODE_VERIFIED, LINK_MODE_TRUSTED, LINK_MODE_OFF):
        logger.warning("Unknown ACCOUNT_LINK_BY_EMAIL=%r; using 'verified'", mode)
        return LINK_MODE_VERIFIED
    return mode


def generate_member_id(db: Session, attempts: int = 10) -> str:
    """Short, unique library card number such as ``M3F9A12BC``."""

    for _ in range(attempts):
        candidate = f"M{secrets.token_hex(4).upper()}"
        exists = db.execute(select(User.id).where(User.member_id == candidate)).first()
        if exists is None:
            return candidate
    raise RuntimeError("Could not allocate a unique member number")


def email_is_verified(identity: Mapping[str, Any]) -> bool:
    value = identity.get("email_verified")
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"true", "1", "yes"}


def _user_references():
    """Every column that stores a ``users.id``. Imported lazily to avoid cycles."""

    from app.models.fine import Fine
    from app.models.fine_payment import FinePayment
    from app.models.interactions import Interaction
    from app.models.loan import Loan
    from app.models.monitoring import UserSession
    from app.models.notification import DeviceToken, Notification
    from app.models.reservation import Reservation

    return [
        (Loan, Loan.member_id, None),
        (Reservation, Reservation.member_id, None),
        (Fine, Fine.member_id, None),
        (FinePayment, FinePayment.member_id, None),
        (Interaction, Interaction.user_id, None),
        (DeviceToken, DeviceToken.user_id, None),
        (Notification, Notification.recipient_id, Notification.recipient_type == "user"),
        (UserSession, UserSession.user_id, None),
    ]


@dataclass
class LinkResult:
    user: User
    previous_user_id: str
    moved: dict[str, int]


def find_linkable_record(db: Session, identity: Mapping[str, Any]) -> User | None:
    """The admin-created record this sign-in account may claim, if any."""

    mode = account_link_mode()
    email = str(identity.get("email") or "").strip().lower()
    subject = str(identity.get("sub") or "").strip()
    if mode == LINK_MODE_OFF or not email or not subject:
        return None
    if mode == LINK_MODE_VERIFIED and not email_is_verified(identity):
        logger.info(
            "Account linking skipped: identity provider did not assert email_verified",
            extra={"event": "account.link_skipped", "reason": "email_not_verified"},
        )
        return None

    candidates = (
        db.execute(
            select(User)
            .where(
                func.lower(User.email) == email,
                User.id != subject,
                User.account_origin == ORIGIN_ADMIN,
            )
            .with_for_update()
        )
        .scalars()
        .all()
    )
    if len(candidates) != 1:
        if len(candidates) > 1:
            logger.warning(
                "Account linking skipped: several admin-created records share the email",
                extra={"event": "account.link_skipped", "reason": "ambiguous", "count": len(candidates)},
            )
        return None
    return candidates[0]


def link_record_to_subject(
    db: Session, record: User, subject: str, profile: Mapping[str, Any]
) -> LinkResult:
    """Move *record* (and everything that references it) to ``id = subject``.

    Runs inside the caller's transaction; the caller commits. Admin-entered
    details are kept; empty fields are filled from the identity provider.
    """

    previous_id = record.id
    member_id = record.member_id

    def keep(current: Any, key: str) -> Any:
        return current if current not in (None, "") else profile.get(key)

    linked = User(
        id=subject,
        member_id=None,  # set after the old row is gone (unique index)
        account_origin=ORIGIN_IDENTITY_PROVIDER,
        name=keep(record.name, "name"),
        email=record.email,
        password=record.password,
        phone=keep(record.phone, "phone"),
        address=keep(record.address, "address"),
        profile_image=keep(record.profile_image, "profile_image"),
        profile_image_blob=record.profile_image_blob,
        profile_image_mime_type=record.profile_image_mime_type,
        joined_date=record.joined_date,
        created_at=record.created_at,
    )
    db.add(linked)
    db.flush()

    moved: dict[str, int] = {}
    for model, column, extra_condition in _user_references():
        statement = update(model).where(column == previous_id)
        if extra_condition is not None:
            statement = statement.where(extra_condition)
        result = db.execute(
            statement.values({column.key: subject}).execution_options(synchronize_session=False)
        )
        if result.rowcount:
            moved[model.__tablename__] = result.rowcount

    db.delete(record)
    db.flush()
    linked.member_id = member_id or generate_member_id(db)
    db.flush()
    return LinkResult(user=linked, previous_user_id=previous_id, moved=moved)
