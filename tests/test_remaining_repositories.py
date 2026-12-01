"""Focused unit tests for repository methods not exercised by the starter suite."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.models.message import Message
from app.models.message_receipt import MessageReceipt
from app.models.user_session import UserSession
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.device_token_repository import DeviceTokenRepository
from app.repositories.message_receipt_repository import MessageReceiptRepository
from app.repositories.message_repository import MessageRepository
from app.repositories.user_repository import UserRepository
from app.repositories.user_session_repository import UserSessionRepository


def result_one(value):
    result = MagicMock()
    result.scalar_one.return_value = value
    result.scalar_one_or_none.return_value = value
    return result


def result_scalars(values):
    result = MagicMock()
    result.scalars.return_value.all.return_value = values
    result.scalars.return_value.unique.return_value.all.return_value = values
    return result


@pytest.mark.asyncio
async def test_user_repository_create_and_lookups():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    user = SimpleNamespace(id=uuid4())
    db.execute.return_value = result_one(user)
    assert await UserRepository.create(db, user) is user
    db.add.assert_called_once_with(user)
    db.flush.assert_awaited()
    db.refresh.assert_awaited_with(user)
    assert await UserRepository.get_by_id(db, user.id) is user
    assert await UserRepository.get_by_email(db, "a@example.com") is user
    assert await UserRepository.get_by_username(db, "Aryan") is user


@pytest.mark.asyncio
async def test_user_repository_search_short_query_and_search_results():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    assert await UserRepository.search_users(db, " a ", uuid4()) == []
    db.execute.return_value = result_scalars(["user"])
    assert await UserRepository.search_users(db, "ar%", uuid4()) == ["user"]
    assert await UserRepository.get_all(db) == ["user"]


@pytest.mark.asyncio
async def test_conversation_repository_create_membership_and_queries():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    entity = SimpleNamespace(id=uuid4())
    db.execute.return_value = result_one(entity)
    assert await ConversationRepository.create(db, entity) is entity
    assert await ConversationRepository.add_member(db, entity) is entity
    assert await ConversationRepository.get_by_id(db, entity.id) is entity
    assert (
        await ConversationRepository.get_direct_conversation(db, uuid4(), uuid4())
        is entity
    )
    assert await ConversationRepository.is_member(db, uuid4(), uuid4()) is True
    assert await ConversationRepository.get_member(db, uuid4(), uuid4()) is entity
    await ConversationRepository.remove_member(db, entity)
    db.delete.assert_awaited_with(entity)


@pytest.mark.asyncio
async def test_conversation_repository_list_and_boolean_queries():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    db.execute.return_value = result_scalars([uuid4()])
    assert len(await ConversationRepository.get_co_participant_ids(db, uuid4())) == 1
    assert (
        await ConversationRepository.have_common_conversation(db, uuid4(), uuid4())
        is True
    )
    assert await ConversationRepository.get_user_conversations(db, uuid4())


@pytest.mark.asyncio
async def test_message_repository_crud_and_cursor_validation():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    message = Message(conversation_id=uuid4(), sender_id=uuid4(), content="hello")
    db.execute.return_value = result_one(message)
    assert await MessageRepository.create(db, message) is message
    assert await MessageRepository.get_by_id(db, message.id) is message
    assert await MessageRepository.update(db, message, "updated") is message
    assert message.content == "updated"
    assert await MessageRepository.soft_delete(db, message) is message
    assert message.deleted_at is not None
    with pytest.raises(ValueError, match="Both before_created_at"):
        await MessageRepository.get_conversation_messages(
            db, uuid4(), before_id=uuid4()
        )
    db.execute.return_value = result_scalars([message])
    assert await MessageRepository.get_conversation_messages(db, uuid4()) == [message]


@pytest.mark.asyncio
async def test_message_receipt_repository_create_many_and_status_updates():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    receipt = MessageReceipt(message_id=uuid4(), user_id=uuid4())
    db.execute.return_value = result_one(receipt)
    assert await MessageReceiptRepository.create(db, receipt) is receipt
    assert await MessageReceiptRepository.create_many(db, []) == []
    assert await MessageReceiptRepository.create_many(db, [receipt]) == [receipt]
    assert (
        await MessageReceiptRepository.get_by_message_and_user(
            db, receipt.message_id, receipt.user_id
        )
        is receipt
    )
    db.execute.return_value = result_scalars([receipt])
    assert await MessageReceiptRepository.get_by_message(db, receipt.message_id) == [
        receipt
    ]
    assert await MessageReceiptRepository.mark_delivered(db, receipt) is receipt
    assert await MessageReceiptRepository.mark_read(db, receipt) is receipt
    assert receipt.delivered_at is not None and receipt.read_at is not None


@pytest.mark.asyncio
async def test_user_session_repository_queries_and_mutations():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    from datetime import UTC, datetime, timedelta

    session = UserSession(
        user_id=uuid4(),
        refresh_token_hash="hash",
        family_id=uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db.execute.return_value = result_one(session)
    assert await UserSessionRepository.create(db, session) is session
    assert await UserSessionRepository.get_by_token_hash(db, "hash") is session
    assert await UserSessionRepository.get_by_id(db, session.id) is session
    assert (
        await UserSessionRepository.get_active_session(db, session.id, session.user_id)
        is session
    )
    replacement = UserSession(
        user_id=session.user_id,
        refresh_token_hash="new",
        family_id=session.family_id,
        expires_at=session.expires_at,
    )
    await UserSessionRepository.link_replacement(db, session, replacement)
    assert session.replaced_by_id == replacement.id
    await UserSessionRepository.revoke(db, session)
    db.execute.return_value = SimpleNamespace(rowcount=2, scalars=MagicMock())
    assert await UserSessionRepository.revoke_all_for_user(db, session.user_id) == 2
    db.execute.return_value = result_scalars([session])
    assert await UserSessionRepository.get_active_sessions(db, session.user_id) == [
        session
    ]
    assert await UserSessionRepository.get_sessions_by_family(
        db, session.family_id
    ) == [session]
    db.execute.return_value = SimpleNamespace(rowcount=1)
    assert await UserSessionRepository.revoke_family(db, session.family_id) == 1


@pytest.mark.asyncio
async def test_device_token_repository_hash_and_empty_inputs():
    db = AsyncMock()
    # SQLAlchemy AsyncSession.add/add_all are synchronous methods.
    # Override AsyncMock's coroutine versions to avoid un-awaited warnings.
    db.add = MagicMock()
    db.add_all = MagicMock()
    token = "fcm-token-value"
    assert DeviceTokenRepository.hash_token(token) != token
    assert await DeviceTokenRepository.get_tokens_for_active_users(db, []) == []
    assert await DeviceTokenRepository.delete_by_session_ids(db, []) == 0
    await DeviceTokenRepository.delete_by_tokens(db, [])
    db.execute.return_value = SimpleNamespace(rowcount=3)
    assert await DeviceTokenRepository.delete_by_session_ids(db, [uuid4()]) == 3
    assert await DeviceTokenRepository.delete_all_for_user(db, uuid4()) == 3
    db.execute.return_value = result_one(None)
    assert await DeviceTokenRepository.delete_for_user(db, uuid4(), uuid4()) is False
    assert (
        await DeviceTokenRepository.delete_by_token_for_user(db, token, uuid4())
        is False
    )
