import asyncio
import logging
from uuid import UUID

from firebase_admin import exceptions as firebase_exceptions
from firebase_admin import messaging
from firebase_admin.exceptions import FirebaseError
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.firebase import is_firebase_initialized
from app.database.connection import AsyncSessionLocal
from app.managers.presence_manager import PresenceManager
from app.models.device_token import DeviceToken
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.device_token_repository import DeviceTokenRepository

logger = logging.getLogger(__name__)

_FCM_BATCH_LIMIT = 500
_background_tasks: set[asyncio.Task] = set()


class NotificationService:
    @staticmethod
    async def list_devices(
        db: AsyncSession,
        user_id: UUID,
    ) -> list[DeviceToken]:
        return await DeviceTokenRepository.list_for_user(db, user_id)

    @staticmethod
    async def register_device(
        db: AsyncSession,
        user_id: UUID,
        fcm_token: str,
        platform: str,
        device_name: str | None,
        session_id: UUID | None = None,
    ) -> DeviceToken:
        return await DeviceTokenRepository.register(
            db=db,
            user_id=user_id,
            fcm_token=fcm_token,
            platform=platform,
            device_name=device_name,
            session_id=session_id,
        )

    @staticmethod
    async def remove_device(
        db: AsyncSession,
        device_id: UUID,
        user_id: UUID,
    ) -> bool:
        return await DeviceTokenRepository.delete_for_user(db, device_id, user_id)

    @staticmethod
    async def remove_device_by_token(
        db: AsyncSession,
        fcm_token: str,
        user_id: UUID,
    ) -> bool:
        return await DeviceTokenRepository.delete_by_token_for_user(
            db, fcm_token, user_id
        )

    @staticmethod
    def _build_fcm_message(
        device: DeviceToken,
        conversation_id: UUID,
        sender_id: UUID,
        sender_name: str,
        message_id: UUID,
    ) -> messaging.Message:
        title = f"New message from {sender_name}"
        body = "You have a new message."
        data = {
            "type": "chat.message",
            "conversation_id": str(conversation_id),
            "message_id": str(message_id),
            "sender_id": str(sender_id),
        }

        android_cfg = None
        apns_cfg = None
        webpush_cfg = None

        if device.platform == "android":
            android_cfg = messaging.AndroidConfig(
                priority="high",
                notification=messaging.AndroidNotification(
                    title=title,
                    body=body,
                    tag=str(conversation_id),
                ),
            )
        elif device.platform == "ios":
            apns_cfg = messaging.APNSConfig(
                headers={"apns-priority": "10"},
                payload=messaging.APNSPayload(
                    aps=messaging.Aps(
                        alert=messaging.ApsAlert(title=title, body=body),
                        sound="default",
                        thread_id=str(conversation_id),
                    )
                ),
            )
        elif device.platform == "web":
            webpush_cfg = messaging.WebpushConfig(
                headers={"Urgency": "high"},
                notification=messaging.WebpushNotification(
                    title=title,
                    body=body,
                    tag=str(conversation_id),
                ),
            )

        return messaging.Message(
            token=device.fcm_token,
            notification=messaging.Notification(title=title, body=body),
            data=data,
            android=android_cfg,
            apns=apns_cfg,
            webpush=webpush_cfg,
        )

    @staticmethod
    def _is_permanent_token_error(exc: Exception | None) -> bool:
        return isinstance(
            exc,
            (
                messaging.UnregisteredError,
                messaging.SenderIdMismatchError,
                firebase_exceptions.InvalidArgumentError,
            ),
        )

    @classmethod
    async def notify_conversation_members(
        cls,
        db: AsyncSession | None,
        conversation_id: UUID,
        sender_id: UUID,
        sender_name: str,
        message_id: UUID,
        recipient_ids: list[UUID] | None = None,
    ) -> int:
        """Send generic push notifications to other conversation members.

        Message content is deliberately excluded from the push payload to
        reduce lock-screen privacy exposure. Clients can fetch the message
        after the user opens the conversation.
        """
        if not is_firebase_initialized():
            return 0

        async with AsyncSessionLocal() as read_db:
            if recipient_ids is None:
                conversation = await ConversationRepository.get_by_id(
                    read_db, conversation_id
                )
                if conversation is None:
                    return 0
                target_user_ids = [
                    member.user_id
                    for member in conversation.members
                    if member.user_id != sender_id
                ]
            else:
                target_user_ids = [uid for uid in recipient_ids if uid != sender_id]

            if settings.FCM_SKIP_ONLINE_USERS and target_user_ids:
                filtered_ids: list[UUID] = []
                for uid in target_user_ids:
                    try:
                        if not await PresenceManager.is_user_online(uid):
                            filtered_ids.append(uid)
                    except RedisError:
                        logger.warning(
                            "Could not check presence for user %s; allowing notification",
                            uid,
                            exc_info=True,
                        )
                        filtered_ids.append(uid)
                target_user_ids = filtered_ids

            if not target_user_ids:
                return 0

            devices = await DeviceTokenRepository.get_tokens_for_active_users(
                read_db, target_user_ids
            )

        if not devices:
            return 0

        sent_count = 0
        stale_tokens: list[str] = []

        for offset in range(0, len(devices), _FCM_BATCH_LIMIT):
            device_chunk = devices[offset : offset + _FCM_BATCH_LIMIT]
            fcm_messages = [
                cls._build_fcm_message(
                    device=device,
                    conversation_id=conversation_id,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    message_id=message_id,
                )
                for device in device_chunk
            ]
            try:
                batch_response = await asyncio.to_thread(
                    messaging.send_each, fcm_messages
                )
            except FirebaseError:
                logger.exception(
                    "FCM batch delivery failed for conversation %s",
                    conversation_id,
                )
                continue
            except Exception:
                logger.exception(
                    "Unexpected FCM batch error for conversation %s",
                    conversation_id,
                )
                continue

            for device, response in zip(
                device_chunk, batch_response.responses, strict=False
            ):
                if response.success:
                    sent_count += 1
                elif cls._is_permanent_token_error(response.exception):
                    stale_tokens.append(device.fcm_token)
                    logger.info(
                        "Removing invalid/unregistered FCM device %s (%s)",
                        device.id,
                        type(response.exception).__name__,
                    )
                else:
                    logger.warning(
                        "FCM delivery failed for device %s: %s",
                        device.id,
                        response.exception,
                    )

        if stale_tokens:
            async with AsyncSessionLocal() as cleanup_db:
                await DeviceTokenRepository.delete_by_tokens(cleanup_db, stale_tokens)

        return sent_count

    @classmethod
    def schedule_new_message_notifications(
        cls,
        conversation_id: UUID,
        sender_id: UUID,
        sender_name: str,
        message_id: UUID,
        recipient_ids: list[UUID] | None = None,
    ) -> None:
        if not is_firebase_initialized():
            return

        async def _runner() -> None:
            try:
                await cls.notify_conversation_members(
                    db=None,
                    conversation_id=conversation_id,
                    sender_id=sender_id,
                    sender_name=sender_name,
                    message_id=message_id,
                    recipient_ids=recipient_ids,
                )
            except Exception:
                logger.exception(
                    "Background FCM notification task failed for message %s",
                    message_id,
                )

        task = asyncio.create_task(
            _runner(),
            name=f"fcm-notify-{message_id}",
        )
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
