"""Infrastructure, Redis event routing, schema and FastAPI application smoke tests."""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from starlette.websockets import WebSocketState

from app.schemas.message_receipt import (
    MessageReceiptListResponse,
    MessageReceiptResponse,
)
from app.schemas.presence import PresenceResponse
from app.schemas.session import SessionResponse
from app.schemas.websocket_ticket import WebSocketTicketResponse
from app.websocket.connection_manager import ConnectionManager
from app.websocket.redis_manager import RedisPubSubManager


class FakeSocket:
    def __init__(self, state=WebSocketState.CONNECTED, fail=False):
        self.application_state = state
        self.fail = fail
        self.accept = AsyncMock()
        self.send_json = AsyncMock(side_effect=RuntimeError("closed") if fail else None)


@pytest.mark.asyncio
async def test_connection_manager_connect_send_disconnect_and_counts():
    manager = ConnectionManager()
    uid = uuid4()
    socket = FakeSocket(WebSocketState.CONNECTING)

    await manager.connect(uid, socket)

    socket.accept.assert_awaited_once()
    assert manager.is_user_online(uid)
    assert manager.get_connection_count(uid) == 1
    assert manager.get_total_connections() == 1

    assert await manager.send_personal_message({"type": "ping"}, socket) is True
    assert await manager.send_to_user(uid, {"type": "event"}) == 1
    assert await manager.broadcast({"type": "all"}) == 1

    manager.disconnect(uid, socket)
    manager.disconnect(uid, socket)

    assert not manager.is_user_online(uid)
    assert manager.get_online_users() == []


@pytest.mark.asyncio
async def test_connection_manager_removes_failed_socket():
    manager = ConnectionManager()
    uid = uuid4()
    socket = FakeSocket(fail=True)

    await manager.connect(uid, socket)

    assert await manager.send_to_user(uid, {"type": "event"}) == 0
    assert manager.get_connection_count(uid) == 0


@pytest.mark.asyncio
async def test_redis_pubsub_routes_user_users_and_broadcast(monkeypatch):
    from app.websocket import redis_manager as module

    redis_manager = RedisPubSubManager()
    send_user = AsyncMock()
    broadcast = AsyncMock()

    monkeypatch.setattr(module.connection_manager, "send_to_user", send_user)
    monkeypatch.setattr(module.connection_manager, "broadcast", broadcast)

    uid1, uid2 = uuid4(), uuid4()

    await redis_manager._process_event(
        json.dumps(
            {
                "target": "user",
                "user_id": str(uid1),
                "message": {"x": 1},
            }
        )
    )

    await redis_manager._process_event(
        json.dumps(
            {
                "target": "users",
                "user_ids": [str(uid1), str(uid2)],
                "message": {"x": 2},
            }
        )
    )

    await redis_manager._process_event(
        json.dumps(
            {
                "target": "broadcast",
                "message": {"x": 3},
            }
        )
    )

    assert send_user.await_count == 3
    broadcast.assert_awaited_once_with({"x": 3})


@pytest.mark.asyncio
async def test_redis_pubsub_ignores_bad_and_unknown_events():
    redis_manager = RedisPubSubManager()

    await redis_manager._process_event("not-json")
    await redis_manager._process_event(json.dumps({"target": "unknown", "message": {}}))


def test_additional_response_schemas_validate():
    uid = uuid4()
    now = datetime.now(UTC)

    receipt = MessageReceiptResponse(
        id=uid,
        message_id=uuid4(),
        user_id=uuid4(),
        delivered_at=None,
        read_at=None,
        created_at=now,
    )

    assert MessageReceiptListResponse(receipts=[receipt]).receipts[0].id == uid
    assert PresenceResponse(user_id=uid, is_online=True).is_online is True
    assert (
        SessionResponse(
            id=uid,
            created_at=now,
            expires_at=now,
            last_used_at=None,
        ).id
        == uid
    )
    assert (
        WebSocketTicketResponse(
            ticket="opaque",
            expires_in=30,
        ).expires_in
        == 30
    )

    with pytest.raises(ValidationError):
        WebSocketTicketResponse(ticket="opaque", expires_in=0)


@pytest.mark.asyncio
async def test_application_root_health_and_router_registration():
    from app.main import app, health_check, root

    root_payload = await root()
    health_payload = await health_check()

    assert root_payload["message"] == "Live Chat System API is running"
    assert health_payload["status"] == "healthy"

    paths = set(app.openapi()["paths"])

    assert "/health/database" in paths
    assert any(path.startswith("/api/v1") for path in paths)
