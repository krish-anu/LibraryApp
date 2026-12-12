"""Standardised audit event types.

Action names use ``<domain>.<verb>`` so dashboards can filter a whole domain
with a prefix (``loan.``) or a single operation (``loan.borrowed``).
"""

from __future__ import annotations

from enum import StrEnum


class ResourceType(StrEnum):
    AUTH = "auth"
    SESSION = "session"
    USER = "user"
    BOOK = "book"
    CATEGORY = "category"
    BLOG = "blog"
    VIDEO = "video"
    LOAN = "loan"
    RESERVATION = "reservation"
    FINE = "fine"
    FAVORITE = "favorite"
    NOTIFICATION = "notification"
    DEVICE_TOKEN = "device_token"
    SETTINGS = "settings"
    CONTENT_SYNC = "content_sync"
    AUDIT_LOG = "audit_log"
    API = "api"


class AuditAction(StrEnum):
    # Authentication & sessions
    USER_REGISTERED = "user.registered"
    USER_PROVISIONED = "user.provisioned"
    USER_ACCOUNT_LINKED = "user.account_linked"
    LOGIN = "auth.login"
    LOGIN_FAILED = "auth.login_failed"
    LOGOUT = "auth.logout"
    SESSION_RESTORED = "session.restored"
    SESSION_EXPIRED = "session.expired"
    ROLE_CHANGED = "user.role_changed"
    # Users & profiles
    USER_CREATED = "user.created"
    USER_UPDATED = "user.updated"
    PROFILE_UPDATED = "user.profile_updated"
    USER_DELETED = "user.deleted"
    PROFILE_IMAGE_UPDATED = "user.profile_image_updated"
    PROFILE_IMAGE_DELETED = "user.profile_image_deleted"
    # Catalogue
    BOOK_CREATED = "book.created"
    BOOK_UPDATED = "book.updated"
    BOOK_DELETED = "book.deleted"
    BOOK_IMAGE_UPDATED = "book.image_updated"
    BOOK_IMAGE_DELETED = "book.image_deleted"
    CATEGORY_CREATED = "category.created"
    CATEGORY_UPDATED = "category.updated"
    CATEGORY_DELETED = "category.deleted"
    BLOG_CREATED = "blog.created"
    BLOG_UPDATED = "blog.updated"
    BLOG_DELETED = "blog.deleted"
    VIDEO_CREATED = "video.created"
    VIDEO_UPDATED = "video.updated"
    VIDEO_DELETED = "video.deleted"
    CONTENT_SYNC_RUN = "content_sync.run"
    # Circulation
    LOAN_BORROWED = "loan.borrowed"
    LOAN_RETURNED = "loan.returned"
    LOAN_RENEWED = "loan.renewed"
    RESERVATION_CREATED = "reservation.created"
    RESERVATION_CANCELLED = "reservation.cancelled"
    RESERVATION_READY = "reservation.ready"
    RESERVATION_FULFILLED = "reservation.fulfilled"
    # Fines (administrative approvals / rejections)
    FINE_CREATED = "fine.created"
    FINE_AUTO_ASSESSED = "fine.auto_assessed"
    FINE_WAIVED = "fine.waived"
    FINE_STATUS_CHANGED = "fine.status_changed"
    FINE_PAYMENT_RECORDED = "fine.payment_recorded"
    FINE_DELETED = "fine.deleted"
    # Engagement & notifications
    FAVORITE_ADDED = "favorite.added"
    FAVORITE_REMOVED = "favorite.removed"
    NOTIFICATION_CREATED = "notification.created"
    NOTIFICATIONS_READ_ALL = "notification.read_all"
    DEVICE_TOKEN_REGISTERED = "notification.device_registered"
    DEVICE_TOKEN_REMOVED = "notification.device_removed"
    # Configuration
    SETTINGS_UPDATED = "settings.updated"
    # Security & audit access
    ACCESS_DENIED = "security.access_denied"
    AUDIT_EXPORTED = "audit.exported"
    AUDIT_RECORD_VIEWED = "audit.record_viewed"
    AUDIT_USER_HISTORY_VIEWED = "audit.user_history_viewed"


EVENT_DESCRIPTIONS: dict[str, str] = {
    AuditAction.USER_REGISTERED: "A new account was registered with the identity provider.",
    AuditAction.USER_PROVISIONED: "A local member profile was created on first sign-in.",
    AuditAction.USER_ACCOUNT_LINKED: "An admin-created member record was linked to the user's sign-in account.",
    AuditAction.LOGIN: "A user signed in and an application session was registered.",
    AuditAction.LOGIN_FAILED: "A sign-in attempt observed by the backend was rejected.",
    AuditAction.LOGOUT: "A user explicitly signed out of one application session.",
    AuditAction.SESSION_RESTORED: "A stored session was restored after its previous session expired.",
    AuditAction.SESSION_EXPIRED: "A session ended after exceeding the idle timeout.",
    AuditAction.ROLE_CHANGED: "A user's role differs from the role recorded in their previous session.",
    AuditAction.USER_CREATED: "An administrator created a member account.",
    AuditAction.USER_UPDATED: "An administrator updated a member account.",
    AuditAction.PROFILE_UPDATED: "A member updated their own profile.",
    AuditAction.USER_DELETED: "An administrator deleted a member account.",
    AuditAction.PROFILE_IMAGE_UPDATED: "A profile image was uploaded.",
    AuditAction.PROFILE_IMAGE_DELETED: "A profile image was removed.",
    AuditAction.BOOK_CREATED: "A book was added to the catalogue.",
    AuditAction.BOOK_UPDATED: "Book details were modified.",
    AuditAction.BOOK_DELETED: "A book was removed from the catalogue.",
    AuditAction.BOOK_IMAGE_UPDATED: "A book cover image was uploaded.",
    AuditAction.BOOK_IMAGE_DELETED: "A book cover image was removed.",
    AuditAction.CATEGORY_CREATED: "A category was created.",
    AuditAction.CATEGORY_UPDATED: "A category was modified.",
    AuditAction.CATEGORY_DELETED: "A category was deleted.",
    AuditAction.BLOG_CREATED: "A blog post was created.",
    AuditAction.BLOG_UPDATED: "A blog post was modified.",
    AuditAction.BLOG_DELETED: "A blog post was deleted.",
    AuditAction.VIDEO_CREATED: "A video was created.",
    AuditAction.VIDEO_UPDATED: "A video was modified.",
    AuditAction.VIDEO_DELETED: "A video was deleted.",
    AuditAction.CONTENT_SYNC_RUN: "A Google Sheet content sync was run.",
    AuditAction.LOAN_BORROWED: "A book was borrowed.",
    AuditAction.LOAN_RETURNED: "A borrowed book was returned.",
    AuditAction.LOAN_RENEWED: "A loan was renewed.",
    AuditAction.RESERVATION_CREATED: "A book reservation was placed.",
    AuditAction.RESERVATION_CANCELLED: "A reservation was cancelled.",
    AuditAction.RESERVATION_READY: "A queued reservation became ready for pickup.",
    AuditAction.RESERVATION_FULFILLED: "A reservation was fulfilled by a loan.",
    AuditAction.FINE_CREATED: "An administrator issued a manual fine.",
    AuditAction.FINE_AUTO_ASSESSED: "An overdue fine was assessed automatically on return.",
    AuditAction.FINE_WAIVED: "An administrator waived a fine.",
    AuditAction.FINE_STATUS_CHANGED: "An administrator changed a fine's status.",
    AuditAction.FINE_PAYMENT_RECORDED: "An administrator recorded a fine payment.",
    AuditAction.FINE_DELETED: "An administrator deleted a fine.",
    AuditAction.FAVORITE_ADDED: "A book was added to favourites.",
    AuditAction.FAVORITE_REMOVED: "A book was removed from favourites.",
    AuditAction.NOTIFICATION_CREATED: "A notification was generated for a member or administrators.",
    AuditAction.NOTIFICATIONS_READ_ALL: "All notifications were marked as read.",
    AuditAction.DEVICE_TOKEN_REGISTERED: "A push-notification device token was registered.",
    AuditAction.DEVICE_TOKEN_REMOVED: "A push-notification device token was removed.",
    AuditAction.SETTINGS_UPDATED: "Library system settings were changed.",
    AuditAction.ACCESS_DENIED: "An authenticated user was denied access to a resource.",
    AuditAction.AUDIT_EXPORTED: "An administrator exported an audit report.",
    AuditAction.AUDIT_RECORD_VIEWED: "An administrator viewed audit record details.",
    AuditAction.AUDIT_USER_HISTORY_VIEWED: "An administrator viewed a user's activity history.",
}

AUTH_ACTIONS = (
    AuditAction.LOGIN,
    AuditAction.LOGIN_FAILED,
    AuditAction.LOGOUT,
    AuditAction.SESSION_RESTORED,
    AuditAction.SESSION_EXPIRED,
    AuditAction.USER_REGISTERED,
    AuditAction.USER_PROVISIONED,
    AuditAction.USER_ACCOUNT_LINKED,
    AuditAction.ROLE_CHANGED,
)

# Events that represent members/admins doing library business (used by the
# overview "business activities" counter). Session and audit-access events are
# excluded.
NON_BUSINESS_PREFIXES = ("auth.", "session.", "audit.", "security.", "notification.")


def event_catalog() -> list[dict[str, str]]:
    return [
        {"action": action.value, "description": EVENT_DESCRIPTIONS.get(action, "")}
        for action in AuditAction
    ]
