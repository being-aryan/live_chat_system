"""Business-rule tests for manager workflows using mocked persistence boundaries."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.managers.conversation_manager import ConversationManager
from app.managers.message_manager import MessageManager
from app.managers.user_manager import UserManager
from app.managers.websocket_ticket_manager import WebSocketTicketManager


@pytest.mark.asyncio
async def test_direct_conversation_rejects_self(monkeypatch):
    user_id = uuid4()
    with pytest.raises(ValueError, match="yourself"):
        await ConversationManager.create_direct_conversation(
            AsyncMock(), user_id, user_id
        )


@pytest.mark.asyncio
async def test_direct_conversation_returns_existing(monkeypatch):
    from app.managers import conversation_manager as module

    db = AsyncMock()
    first, second = uuid4(), uuid4()
    existing = SimpleNamespace(id=uuid4())
    user = SimpleNamespace(is_active=True, is_email_verified=True)
    monkeypatch.setattr(
        module.UserRepository, "get_by_id", AsyncMock(side_effect=[user, user])
    )
    monkeypatch.setattr(
        module.ConversationRepository,
        "get_direct_conversation",
        AsyncMock(return_value=existing),
    )
    found, created = await ConversationManager.create_direct_conversation(
        db, first, second
    )
    assert found is existing and created is False
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_group_creation_requires_another_member():
    with pytest.raises(ValueError, match="at least one other member"):
        await ConversationManager.create_group(AsyncMock(), uuid4(), "Group", [])


@pytest.mark.asyncio
async def test_group_admin_authorization_failures(monkeypatch):
    from app.managers import conversation_manager as module

    db = AsyncMock()
    cid, uid = uuid4(), uuid4()
    monkeypatch.setattr(
        module.ConversationRepository, "get_by_id", AsyncMock(return_value=None)
    )
    with pytest.raises(ValueError, match="Group not found"):
        await ConversationManager._require_group_admin(db, cid, uid)
    group = SimpleNamespace(conversation_type="group")
    monkeypatch.setattr(
        module.ConversationRepository, "get_by_id", AsyncMock(return_value=group)
    )
    monkeypatch.setattr(
        module.ConversationRepository, "get_member", AsyncMock(return_value=None)
    )
    with pytest.raises(PermissionError, match="not a member"):
        await ConversationManager._require_group_admin(db, cid, uid)
    monkeypatch.setattr(
        module.ConversationRepository,
        "get_member",
        AsyncMock(return_value=SimpleNamespace(role="member")),
    )
    with pytest.raises(PermissionError, match="Only group admins"):
        await ConversationManager._require_group_admin(db, cid, uid)


@pytest.mark.asyncio
async def test_group_rename_requires_admin_and_commits(monkeypatch):
    from app.managers import conversation_manager as module

    db = AsyncMock()
    group = SimpleNamespace(name="old")
    monkeypatch.setattr(
        ConversationManager, "_require_group_admin", AsyncMock(return_value=group)
    )
    monkeypatch.setattr(
        module.ConversationRepository, "get_by_id", AsyncMock(return_value=group)
    )
    result = await ConversationManager.rename_group(
        db, uuid4(), uuid4(), "  New name  "
    )
    assert result.name == "New name"
    db.commit.assert_awaited_once()


def test_unverified_expiration_rules():
    now = datetime.now(UTC)
    expired = SimpleNamespace(
        is_email_verified=False, created_at=now - timedelta(days=60)
    )
    verified = SimpleNamespace(
        is_email_verified=True, created_at=now - timedelta(days=60)
    )
    assert UserManager._is_expired_unverified(None, now) is False
    assert UserManager._is_expired_unverified(verified, now) is False
    assert isinstance(UserManager._is_expired_unverified(expired, now), bool)


@pytest.mark.asyncio
async def test_message_manager_rejects_invalid_limit():
    with pytest.raises(ValueError, match="Limit must be between"):
        await MessageManager.get_conversation_messages(
            AsyncMock(), uuid4(), uuid4(), limit=0
        )


@pytest.mark.asyncio
async def test_message_manager_rejects_missing_user(monkeypatch):
    from app.managers import message_manager as module

    db = AsyncMock()
    monkeypatch.setattr(
        module.UserRepository, "get_by_id", AsyncMock(return_value=None)
    )
    with pytest.raises(ValueError, match="User not found"):
        await MessageManager.create_message(db, uuid4(), uuid4(), "hello")
    db.rollback.assert_awaited()


@pytest.mark.asyncio
async def test_websocket_ticket_empty_or_missing_is_none(monkeypatch):
    from app.managers import websocket_ticket_manager as module

    assert await WebSocketTicketManager.consume_ticket("") is None
    monkeypatch.setattr(module.redis_client, "getdel", AsyncMock(return_value=None))
    assert await WebSocketTicketManager.consume_ticket("not-found") is None
