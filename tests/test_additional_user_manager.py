from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.managers.user_manager import UserManager


def test_expired_unverified_user_detection():
    now = datetime.now(UTC)
    expired = SimpleNamespace(
        is_email_verified=False,
        created_at=now - timedelta(days=3),
    )
    verified = SimpleNamespace(
        is_email_verified=True, created_at=now - timedelta(days=3)
    )
    recent = SimpleNamespace(is_email_verified=False, created_at=now)

    assert UserManager._is_expired_unverified(expired, now) is True
    assert UserManager._is_expired_unverified(verified, now) is False
    assert UserManager._is_expired_unverified(recent, now) is False
    assert UserManager._is_expired_unverified(None, now) is False


@pytest.mark.asyncio
async def test_get_user_by_email_normalizes_email(monkeypatch):
    expected = object()
    repository = AsyncMock(return_value=expected)
    monkeypatch.setattr(
        "app.managers.user_manager.UserRepository.get_by_email", repository
    )

    result = await UserManager.get_user_by_email(object(), "  PERSON@Example.COM ")

    assert result is expected
    repository.assert_awaited_once_with(
        repository.call_args.args[0], "person@example.com"
    )


@pytest.mark.asyncio
async def test_authenticate_user_returns_none_when_user_missing(monkeypatch):
    lookup = AsyncMock(return_value=None)
    password_check = __import__("unittest.mock", fromlist=["patch"]).patch(
        "app.managers.user_manager.verify_password", return_value=False
    )
    monkeypatch.setattr("app.managers.user_manager.UserRepository.get_by_email", lookup)
    with password_check as verify:
        result = await UserManager.authenticate_user(
            object(), " PERSON@EXAMPLE.COM ", "password"
        )

    assert result is None
    assert lookup.await_args.args[1] == "person@example.com"
    verify.assert_called_once()


@pytest.mark.asyncio
async def test_authenticate_user_rejects_wrong_password_and_inactive_user(monkeypatch):
    user = SimpleNamespace(password_hash="hashed", is_active=True)
    lookup = AsyncMock(return_value=user)
    monkeypatch.setattr("app.managers.user_manager.UserRepository.get_by_email", lookup)
    monkeypatch.setattr("app.managers.user_manager.verify_password", lambda *_: False)
    assert await UserManager.authenticate_user(object(), "a@b.com", "bad") is None

    monkeypatch.setattr("app.managers.user_manager.verify_password", lambda *_: True)
    user.is_active = False
    assert await UserManager.authenticate_user(object(), "a@b.com", "good") is None

    user.is_active = True
    assert await UserManager.authenticate_user(object(), "a@b.com", "good") is user
