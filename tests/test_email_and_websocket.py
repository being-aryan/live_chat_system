from unittest.mock import patch
from uuid import uuid4

import pytest
from starlette.websockets import WebSocketState

from app.services.email_service import EmailService
from app.websocket.connection_manager import ConnectionManager


class FakeSocket:
    def __init__(self, fail=False):
        self.application_state = WebSocketState.CONNECTED
        self.fail = fail
        self.accepted = False
        self.messages = []
    async def accept(self): self.accepted = True
    async def send_json(self, data):
        if self.fail: raise RuntimeError("closed")
        self.messages.append(data)


def test_email_header_sanitization_and_masking():
    assert EmailService._sanitize_header("hello\r\nworld") == "hello  world"
    assert EmailService._mask_email("person@example.com") == "pe***@example.com"
    assert EmailService._mask_email("invalid") == "***"


def test_email_configuration_rejects_missing_values(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    with pytest.raises(RuntimeError):
        EmailService.validate_configuration()


@pytest.mark.asyncio
async def test_connect_and_disconnect_manage_socket_state():
    manager, user_id, socket = ConnectionManager(), uuid4(), FakeSocket()
    await manager.connect(user_id, socket)
    assert manager.is_user_online(user_id)
    assert manager.get_connection_count(user_id) == 1
    assert manager.get_total_connections() == 1
    manager.disconnect(user_id, socket)
    assert not manager.is_user_online(user_id)


@pytest.mark.asyncio
async def test_connect_does_not_accept_already_connected_socket():
    manager, socket = ConnectionManager(), FakeSocket()
    await manager.connect(uuid4(), socket)
    assert socket.accepted is False


@pytest.mark.asyncio
async def test_personal_send_success_and_failure():
    manager = ConnectionManager()
    good, bad = FakeSocket(), FakeSocket(fail=True)
    assert await manager.send_personal_message({"type": "x"}, good)
    assert good.messages == [{"type": "x"}]
    assert not await manager.send_personal_message({"type": "x"}, bad)


@pytest.mark.asyncio
async def test_send_to_user_cleans_failed_connections():
    manager, user_id = ConnectionManager(), uuid4()
    good, bad = FakeSocket(), FakeSocket(fail=True)
    await manager.connect(user_id, good)
    await manager.connect(user_id, bad)
    assert await manager.send_to_user(user_id, {"type": "message.new"}) == 1
    assert manager.get_connection_count(user_id) == 1


@pytest.mark.asyncio
async def test_broadcast_reaches_all_users():
    manager, first, second = ConnectionManager(), FakeSocket(), FakeSocket()
    await manager.connect(uuid4(), first)
    await manager.connect(uuid4(), second)
    assert await manager.broadcast({"type": "announcement"}) == 2
    assert len(first.messages) == len(second.messages) == 1
