import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, text

from tests.integration.conftest import BACKEND, PASSWORD

pytestmark = pytest.mark.integration


def cli(url: str, *args: str, password: str = PASSWORD) -> subprocess.CompletedProcess[str]:
    env = os.environ | {
        "DATABASE_URL": url,
        "REDIS_URL": "redis://127.0.0.1:1/0",
        "ADMIN_PASSWORD": password,
    }
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def query(url: str, statement: str) -> list[tuple[object, ...]]:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(statement))]
    finally:
        engine.dispose()


def test_create_admin_then_suspend_from_the_command_line(database_url: str) -> None:
    assert cli(database_url, "create-admin", "Boss@Example.com", "Boss").returncode == 0
    assert query(database_url, "SELECT email, role FROM users") == [("boss@example.com", "admin")]

    duplicate = cli(database_url, "create-admin", "boss@example.com", "Boss")
    assert duplicate.returncode == 1 and "already exists" in duplicate.stderr

    done = cli(database_url, "set-status", "boss@example.com", "suspended", "Laptop stolen")
    assert done.returncode == 0, done.stderr
    assert query(database_url, "SELECT status FROM users") == [("suspended",)]
    assert query(database_url, "SELECT action, actor_id FROM audit_logs ORDER BY id") == [
        ("user.create_admin", None),
        ("user.suspend", None),
    ]


@pytest.mark.parametrize(
    ("email", "password"), [("not-an-email", PASSWORD), ("a@example.com", "short")]
)
def test_create_admin_validates_input(database_url: str, email: str, password: str) -> None:
    assert cli(database_url, "create-admin", email, "X", password=password).returncode == 1
    assert query(database_url, "SELECT count(*) FROM users") == [(0,)]
