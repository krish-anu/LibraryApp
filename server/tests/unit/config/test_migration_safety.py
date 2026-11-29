from scripts.migrations.migrate_startup_schema import MIGRATION_STATEMENTS


def test_startup_migration_contains_no_destructive_schema_statements():
    normalized = [" ".join(statement.upper().split()) for statement in MIGRATION_STATEMENTS]
    destructive_prefixes = ("DROP ", "TRUNCATE ")

    assert not [
        statement
        for statement in normalized
        if statement.startswith(destructive_prefixes)
    ]


def test_default_settings_seed_populates_required_renewal_limit():
    seed = next(
        statement
        for statement in MIGRATION_STATEMENTS
        if "INSERT INTO settings" in statement
    )

    assert "max_renewals" in seed
    assert "sheet_sync_enabled" in seed
    assert "sheet_sync_interval_days" in seed
