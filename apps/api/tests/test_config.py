import pytest

from app.core.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("DATABASE_URL", "DB_HOST", "DB_USER", "DB_PASSWORD", "DB_PORT", "DB_NAME"):
        monkeypatch.delenv(k, raising=False)


def test_database_url_is_assembled_from_parts_with_escaping() -> None:
    s = Settings(_env_file=None, db_host="db.internal", db_user="app", db_password="p@ss/w:rd")
    assert s.database_url == "postgresql+asyncpg://app:p%40ss%2Fw%3Ard@db.internal:5432/faultline"


def test_explicit_database_url_wins() -> None:
    s = Settings(_env_file=None, db_host="db.internal", database_url="postgresql+asyncpg://x@y/z")
    assert s.database_url == "postgresql+asyncpg://x@y/z"


def test_default_database_url_without_host() -> None:
    assert "localhost" in Settings(_env_file=None).database_url
