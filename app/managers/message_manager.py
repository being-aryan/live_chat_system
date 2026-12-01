import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.managers.presence_manager import PresenceManager
from app.models.message import Message
from app.models.message_receipt import MessageReceipt
from app.repositories.conversation_repository import (
    ConversationRepository,
)
from app.repositories.message_receipt_repository import (
    MessageReceiptRepository,
)
from app.repositories.message_repository import MessageRepository
from app.repositories.user_repository import UserRepository
from app.schemas.message_receipt import MessageReceiptResponse
from app.websocket.redis_manager import redis_pubsub_manager

logger = logging.getLogger(__name__)


class MessageManager:
    @staticmethod
    async def _publish_receipt_updates(
        receipts: list[MessageReceipt],
        event_type: str,
    ) -> None:
        for receipt in receipts:
            try:
                message = receipt.message
                if message is None:
                    continue
                payload = MessageReceiptResponse.model_validate(receipt).model_dump(
                    mode="json"
                )
                await redis_pubsub_manager.publish_to_user(
                    user_id=message.sender_id,
                    message={"type": event_type, "data": payload},
                )
            except Exception:
                logger.exception(
                    "Failed to publish %s event for receipt %s",
                    event_type,
                    receipt.id,
                )

    @staticmethod
    async def create_message(
        db: AsyncSession,
        conversation_id: UUID,
        current_user_id: UUID,
        content: str,
    ) -> Message:
        try:
            user = await UserRepository.get_by_id(
                db,
                current_user_id,
            )

            if user is None:
                raise ValueError("User not found")

            if not user.is_active:
                raise PermissionError("User account is inactive")
            if not user.is_email_verified:
                raise PermissionError("Email verification is required")

            conversation = await ConversationRepository.get_by_id(
                db,
                conversation_id,
            )

            if conversation is None:
                raise ValueError("Conversation not found")

            is_member = await ConversationRepository.is_member(
                db,
                conversation_id,
                current_user_id,
            )

            if not is_member:
                raise PermissionError("You are not a member of this conversation")

            message = Message(
                conversation_id=conversation_id,
                sender_id=current_user_id,
                content=content,
            )

            message = await MessageRepository.create(
                db,
                message,
            )

            receipts = [
                MessageReceipt(
                    message_id=message.id,
                    user_id=member.user_id,
                )
                for member in conversation.members
                if member.user_id != current_user_id
            ]

            await MessageReceiptRepository.create_many(
                db,
                receipts,
            )

            await db.commit()
            refreshed = await db.execute(
                select(Message)
                .options(selectinload(Message.sender), selectinload(Message.receipts))
                .where(Message.id == message.id)
            )
            message = refreshed.scalar_one()
            await PresenceManager.record_user_active(current_user_id)

            return message

        except Exception:
            await db.rollback()
            raise

    @staticmethod
    async def get_conversation_messages(
        db: AsyncSession,
        conversation_id: UUID,
        current_user_id: UUID,
        limit: int = 50,
        before_created_at: datetime | None = None,
        before_id: UUID | None = None,
    ) -> list[Message]:
        try:
            if limit < 1 or limit > 100:
                raise ValueError("Limit must be between 1 and 100")

            conversation = await ConversationRepository.get_by_id(
                db,
                conversation_id,
            )

            if conversation is None:
                raise ValueError("Conversation not found")

            is_member = await ConversationRepository.is_member(
                db,
                conversation_id,
                current_user_id,
            )

            if not is_member:
                raise PermissionError("You are not a member of this conversation")

            # Only write when there are newly delivered receipts. Streamlit polls
            # this endpoint every 3 seconds, so an unconditional UPDATE/COMMIT
            # would create needless database traffic.
            now = datetime.now(UTC)
            pending_result = await db.execute(
                select(MessageReceipt.id)
                .join(Message, Message.id == MessageReceipt.message_id)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.sender_id != current_user_id,
                    MessageReceipt.user_id == current_user_id,
                    MessageReceipt.delivered_at.is_(None),
                )
            )
            pending_receipt_ids = list(pending_result.scalars().all())
            if pending_receipt_ids:
                update_result = await db.execute(
                    update(MessageReceipt)
                    .where(
                        MessageReceipt.id.in_(pending_receipt_ids),
                        MessageReceipt.delivered_at.is_(None),
                    )
                    .values(delivered_at=now)
                    .returning(MessageReceipt.id)
                )
                updated_receipt_ids = list(update_result.scalars().all())
                if updated_receipt_ids:
                    await db.commit()
                    receipt_result = await db.execute(
                        select(MessageReceipt)
                        .options(selectinload(MessageReceipt.message))
                        .where(MessageReceipt.id.in_(updated_receipt_ids))
                    )
                    await MessageManager._publish_receipt_updates(
                        list(receipt_result.scalars().all()),
                        "message.delivered",
                    )
            await PresenceManager.record_user_active(current_user_id)

            return await MessageRepository.get_conversation_messages(
                db,
                conversation_id,
                limit,
                before_created_at,
                before_id,
            )

        except Exception:
            await db.rollback()
            raise

    @staticmethod
    async def update_message(
        db: AsyncSession,
        message_id: UUID,
        current_user_id: UUID,
        content: str,
    ) -> Message:
        try:
            user = await UserRepository.get_by_id(
                db,
                current_user_id,
            )

            if user is None:
                raise ValueError("User not found")

            if not user.is_active:
                raise PermissionError("User account is inactive")
            if not user.is_email_verified:
                raise PermissionError("Email verification is required")

            message = await MessageRepository.get_by_id(
                db,
                message_id,
            )

            if message is None:
                raise ValueError("Message not found")

            is_member = await ConversationRepository.is_member(
                db,
                message.conversation_id,
                current_user_id,
            )

            if not is_member:
                raise PermissionError("You are not a member of this conversation")

            if message.sender_id != current_user_id:
                raise PermissionError("You can only edit your own messages")

            if message.deleted_at is not None:
                raise ValueError("Cannot update a deleted message")

            message = await MessageRepository.update(
                db,
                message,
                content,
            )

            await db.commit()
            refreshed = await db.execute(
                select(Message)
                .options(selectinload(Message.sender), selectinload(Message.receipts))
                .where(Message.id == message.id)
            )
            message = refreshed.scalar_one()
            await PresenceManager.record_user_active(current_user_id)

            return message

        except Exception:
            await db.rollback()
            raise

    @staticmethod
    async def delete_message(
        db: AsyncSession,
        message_id: UUID,
        current_user_id: UUID,
    ) -> Message:
        try:
            user = await UserRepository.get_by_id(
                db,
                current_user_id,
            )

            if user is None:
                raise ValueError("User not found")

            if not user.is_active:
                raise PermissionError("User account is inactive")
            if not user.is_email_verified:
                raise PermissionError("Email verification is required")

            message = await MessageRepository.get_by_id(
                db,
                message_id,
            )

            if message is None:
                raise ValueError("Message not found")

            is_member = await ConversationRepository.is_member(
                db,
                message.conversation_id,
                current_user_id,
            )

            if not is_member:
                raise PermissionError("You are not a member of this conversation")

            if message.sender_id != current_user_id:
                raise PermissionError("You can only delete your own messages")

            if message.deleted_at is not None:
                raise ValueError("Message is already deleted")

            message = await MessageRepository.soft_delete(
                db,
                message,
            )

            await db.commit()
            refreshed = await db.execute(
                select(Message)
                .options(selectinload(Message.sender), selectinload(Message.receipts))
                .where(Message.id == message.id)
            )
            message = refreshed.scalar_one()
            await PresenceManager.record_user_active(current_user_id)

            return message

        except Exception:
            await db.rollback()
            raise
