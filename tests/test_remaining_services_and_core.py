"""Service helper and core security/rate-limit tests with external systems mocked."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.services.email_service import EmailService
from app.services.notification_service import NotificationService


def make_request(headers=None, client_host="127.0.0.1"):
    headers = headers or []
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
        "client": (client_host, 1234),
        "server": ("test", 80),
        "scheme": "http",
        "query_string": b"",
    }
    return Request(scope)


def test_email_service_header_and_email_mask_helpers():
    assert EmailService._sanitize_header("hello\r\nworld") == "hello  world"
    masked = EmailService._mask_email("aryan@example.com")
    assert "@example.com" in masked
    assert "aryan" not in masked


def test_notification_fcm_message_platforms():
    conversation_id, sender_id, message_id = uuid4(), uuid4(), uuid4()
    for platform in ("android", "ios", "web", "unknown"):
        device = SimpleNamespace(platform=platform, fcm_token="token")
        message = NotificationService._build_fcm_message(
            device, conversation_id, sender_id, "Sender", message_id
        )
        assert message.token == "token"
        assert message.data["type"] == "chat.message"
        assert "content" not in message.data


def test_notification_permanent_token_error_classifier():
    assert NotificationService._is_permanent_token_error(None) is False


@pytest.mark.asyncio
async def test_rate_limit_success_and_limit_exceeded(monkeypatch):
    from app.core import rate_limit as module

    request = make_request()
    monkeypatch.setattr(module.redis_client, "eval", AsyncMock(return_value=1))
    await module.enforce_rate_limit(
        request, "test", identity="User@Example.com", limit=1, window_seconds=60
    )
    monkeypatch.setattr(module.redis_client, "eval", AsyncMock(return_value=2))
    with pytest.raises(HTTPException) as exc:
        await module.enforce_rate_limit(
            request, "test", identity="User@Example.com", limit=1, window_seconds=60
        )
    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "60"


@pytest.mark.asyncio
async def test_rate_limit_redis_failure_returns_503(monkeypatch):
    from redis.exceptions import RedisError

    from app.core import rate_limit as module

    monkeypatch.setattr(
        module.redis_client, "eval", AsyncMock(side_effect=RedisError("offline"))
    )
    with pytest.raises(HTTPException) as exc:
        await module.enforce_rate_limit(
            make_request(), "test", limit=1, window_seconds=60
        )
    assert exc.value.status_code == 503
