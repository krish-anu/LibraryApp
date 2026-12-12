"""Idempotent DDL/backfill for member numbers and account linking.

Applied at API startup (``app.core.lifespan``) and by
``scripts/migrations/migrate_startup_schema.py``. Every statement can be run
any number of times. No statement drops data. Statements avoid ``%``
because they are executed through ``exec_driver_sql``.
"""

ACCOUNT_MIGRATION_STATEMENTS: list[str] = [
    # Where a users row came from: 'admin' (created in the admin portal, no
    # identity-provider account yet) or 'identity_provider' (id = Asgardeo sub).
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS account_origin TEXT",
    # Backfill before member numbers change: rows auto-provisioned on first
    # sign-in used the Asgardeo subject as member_id.
    """
    UPDATE users
    SET account_origin = CASE WHEN member_id = id THEN 'identity_provider' ELSE 'admin' END
    WHERE account_origin IS NULL
    """,
    # Give every member a short library card number (M + 8 hex characters)
    # instead of the long identity-provider subject.
    """
    DO $$
    DECLARE
        r RECORD;
        candidate TEXT;
    BEGIN
        FOR r IN SELECT id FROM users WHERE member_id IS NULL OR member_id = '' OR member_id = id LOOP
            LOOP
                candidate := 'M' || upper(substr(md5(random()::text || clock_timestamp()::text || r.id), 1, 8));
                EXIT WHEN NOT EXISTS (SELECT 1 FROM users WHERE member_id = candidate);
            END LOOP;
            UPDATE users SET member_id = candidate WHERE id = r.id;
        END LOOP;
    END
    $$;
    """,
    # Enforce unique card numbers when the existing data allows it. If legacy
    # duplicates exist, the index is skipped (and retried on the next start)
    # instead of failing startup.
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_indexes WHERE indexname = 'ux_users_member_id'
        ) AND NOT EXISTS (
            SELECT member_id FROM users
            WHERE member_id IS NOT NULL
            GROUP BY member_id HAVING count(*) > 1
        ) THEN
            CREATE UNIQUE INDEX ux_users_member_id ON users (member_id)
            WHERE member_id IS NOT NULL;
        END IF;
    END
    $$;
    """,
    "CREATE INDEX IF NOT EXISTS ix_users_email_lower ON users (lower(email))",
]
