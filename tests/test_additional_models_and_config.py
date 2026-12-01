import pytest
from pydantic import ValidationError

from app.config import Settings


def test_settings_normalize_postgres_url_and_environment():
    settings = Settings(
        DATABASE_URL="postgresql://user:pass@localhost/chat",
        JWT_SECRET_KEY="x" * 40,
        ENVIRONMENT="  TEST  ",
    )
    assert settings.DATABASE_URL.startswith("postgresql+asyncpg://")
    assert settings.ENVIRONMENT == "test"


def test_settings_reject_invalid_database_scheme():
    with pytest.raises(ValidationError):
        Settings(DATABASE_URL="sqlite:///test.db", JWT_SECRET_KEY="x" * 40)


def test_settings_reject_wildcard_origins():
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+asyncpg://user:pass@localhost/chat",
            JWT_SECRET_KEY="x" * 40,
            ALLOWED_ORIGINS=["*"],
        )


def test_settings_reject_debug_in_production():
    with pytest.raises(ValidationError):
        Settings(
            DATABASE_URL="postgresql+asyncpg://user:pass@localhost/chat",
            JWT_SECRET_KEY="x" * 40,
            ENVIRONMENT="production",
            DEBUG=True,
        )
