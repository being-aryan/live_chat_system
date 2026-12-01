import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from redis.exceptions import RedisError

from app.managers.websocket_ticket_manager import WebSocketTicketManager


@pytest.mark.asyncio
async def test_create_ticket_stores_hashed_key_and_expiry(monkeypatch):
    set_value = AsyncMock(return_value=True)
    monkeypatch.setattr(
        "app.managers.websocket_ticket_manager.redis_client.set", set_value
    )
    user_id, session_id = uuid4(), uuid4()

    ticket = await WebSocketTicketManager.create_ticket(user_id, session_id, 123456)

    kwargs = set_value.await_args.kwargs
    assert ticket
    assert ticket not in kwargs["name"]
    assert kwargs["ex"] == WebSocketTicketManager.TICKET_EXPIRE_SECONDS
    payload = json.loads(kwargs["value"])
    assert payload == {
        "user_id": str(user_id),
        "session_id": str(session_id),
        "access_expires_at": 123456,
    }


@pytest.mark.asyncio
async def test_create_ticket_fails_after_three_collisions(monkeypatch):
    set_value = AsyncMock(return_value=False)
    monkeypatch.setattr(
        "app.managers.websocket_ticket_manager.redis_client.set", set_value
    )

    with pytest.raises(RedisError):
        await WebSocketTicketManager.create_ticket(uuid4(), uuid4(), 123)

    assert set_value.await_count == 3


@pytest.mark.asyncio
async def test_consume_ticket_decodes_payload_once(monkeypatch):
    user_id, session_id = uuid4(), uuid4()
    raw = json.dumps(
        {
            "user_id": str(user_id),
            "session_id": str(session_id),
            "access_expires_at": 987,
        }
    )
    getdel = AsyncMock(return_value=raw)
    monkeypatch.setattr(
        "app.managers.websocket_ticket_manager.redis_client.getdel", getdel
    )

    result = await WebSocketTicketManager.consume_ticket("one-time-ticket")

    assert result == (user_id, session_id, 987)
    getdel.assert_awaited_once()


@pytest.mark.asyncio
async def test_consume_ticket_rejects_malformed_payload(monkeypatch):
    getdel = AsyncMock(return_value='{"user_id":"bad"}')
    monkeypatch.setattr(
        "app.managers.websocket_ticket_manager.redis_client.getdel", getdel
    )

    assert await WebSocketTicketManager.consume_ticket("ticket") is None
