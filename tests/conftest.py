"""Test configuration: set safe required settings before importing the app."""

import os

os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/live_chat_test"
)
os.environ.setdefault(
    "JWT_SECRET_KEY", "unit-test-only-secret-key-at-least-32-characters"
)
os.environ.setdefault(
    "OTP_SECRET_KEY", "unit-test-only-otp-secret-at-least-32-characters"
)
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("ALLOWED_ORIGINS", ' ["http://localhost:8501"] ')

import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"
