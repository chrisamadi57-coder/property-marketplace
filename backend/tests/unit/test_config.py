import pytest
from pydantic import ValidationError

from app.core.config import Settings
from tests.conftest import FAKE_DATABASE_URL, FAKE_REDIS_URL, make_settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "REDIS_URL", "APP_ENV", "WHATSAPP_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def test_database_and_redis_urls_are_required() -> None:
    with pytest.raises(ValidationError) as error:
        Settings()
    assert {item["loc"][0] for item in error.value.errors()} == {"database_url", "redis_url"}


def test_values_are_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", FAKE_DATABASE_URL)
    monkeypatch.setenv("REDIS_URL", FAKE_REDIS_URL)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_URL", "https://example.com")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "")
    settings = Settings()
    assert settings.app_env == "production"
    assert settings.whatsapp_access_token is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("database_url", "postgresql://user:hunter2@host/db"),
        ("database_url", "sqlite:///hunter2.db"),
        ("redis_url", "http://:hunter2@host"),
        ("health_check_timeout_seconds", 0),
        ("app_env", "staging-typo"),
    ],
)
def test_invalid_values_are_rejected_without_echoing_them(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(**{field: value})
    assert "hunter2" not in str(error.value)


def test_secrets_are_masked_in_repr() -> None:
    settings = make_settings(whatsapp_app_secret="s3cret-app", storage_secret_key="s3cret-key")
    rendered = f"{settings!r} {settings}"
    for secret in ("s3cret-db", "s3cret-redis", "s3cret-app", "s3cret-key"):
        assert secret not in rendered
