import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.integration.conftest import DatabaseFactory, alembic_config

pytestmark = pytest.mark.integration

TABLES = {
    "saved_searches",
    "listing_matches",
    "outbox_events",
    "notification_consents",
    "webhook_events",
    "conversations",
    "conversation_messages",
    "users",
    "agents",
    "user_sessions",
    "audit_logs",
    "locations",
    "properties",
    "listings",
    "property_images",
    "agent_documents",
    "reports",
}


def tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names(schema="public"))
    finally:
        engine.dispose()


def run(url: str, statement: str) -> object:
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            result = connection.execute(text(statement))
            return result.scalar() if result.returns_rows else None
    finally:
        engine.dispose()


def test_upgrade_from_empty_then_downgrade_then_upgrade(databases: DatabaseFactory) -> None:
    url = databases.create()
    config = alembic_config(url)
    head = ScriptDirectory.from_config(config).get_current_head()

    command.upgrade(config, "head")
    assert tables(url) >= TABLES
    assert run(url, "SELECT version_num FROM alembic_version") == head
    assert str(run(url, "SELECT postgis_version()")).startswith("3")

    command.downgrade(config, "base")
    assert not TABLES & tables(url)
    command.upgrade(config, "head")
    command.upgrade(config, "head")  # running again is a no-op
    assert tables(url) >= TABLES


def test_models_and_migrations_do_not_drift(database_url: str) -> None:
    command.check(alembic_config(database_url))  # raises if autogenerate finds a difference


@pytest.mark.parametrize(
    ("columns", "values", "constraint"),
    [
        ("display_name, role", "'x', 'seeker'", "ck_users_has_identifier"),
        ("email, display_name, role", "'A@b.com', 'x', 'seeker'", "ck_users_email_lowercase"),
        ("phone_e164, display_name, role", "'0803', 'x', 'seeker'", "ck_users_phone_e164_format"),
        ("email, display_name, role", "'a@b.com', 'x', 'root'", "ck_users_role_valid"),
        (
            "whatsapp_user_id, password_hash, display_name, role",
            "'NG.1', 'h', 'x', 'seeker'",
            "ck_users_password_needs_email",
        ),
    ],
)
def test_database_rejects_invalid_users(
    database_url: str, columns: str, values: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        run(database_url, f"INSERT INTO users ({columns}) VALUES ({values})")


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_logs SET action='y'", "DELETE FROM audit_logs", "TRUNCATE audit_logs"],
)
def test_audit_log_is_append_only(database_url: str, statement: str) -> None:
    run(
        database_url,
        "INSERT INTO audit_logs (action, entity_type, entity_id) VALUES ('x','user',uuidv7())",
    )
    with pytest.raises(DBAPIError, match="append-only"):
        run(database_url, statement)
    assert run(database_url, "SELECT action FROM audit_logs") == "x"
