import hashlib
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.device_token import DeviceToken
from app.models.user import User


class DeviceTokenRepository:
    @staticmethod
    def hash_token(fcm_token: str) -> str:
        return hashlib.sha256(fcm_token.encode("utf-8")).hexdigest()

    @staticmethod
    async def register(
        db: AsyncSession,
        user_id: UUID,
        fcm_token: str,
        platform: str,
        device_name: str | None,
        session_id: UUID | None = None,
    ) -> DeviceToken:
        token_hash = DeviceTokenRepository.hash_token(fcm_token)

        stmt = (
            pg_insert(DeviceToken)
            .values(
                user_id=user_id,
                session_id=session_id,
                fcm_token=fcm_token,
                token_hash=token_hash,
                platform=platform,
                device_name=device_name,
            )
            .on_conflict_do_update(
                index_elements=["token_hash"],
                set_={
                    "user_id": user_id,
                    "session_id": session_id,
                    "fcm_token": fcm_token,
                    "platform": platform,
                    "device_name": device_name,
                    "updated_at": func.now(),
                },
            )
            .returning(DeviceToken.id)
        )
        result = await db.execute(stmt)
        device_id = result.scalar_one()

        # Bound tokens per user so one member cannot amplify FCM fan-out.
        existing_ids_result = await db.execute(
            select(DeviceToken.id)
            .where(DeviceToken.user_id == user_id)
            .order_by(DeviceToken.updated_at.desc(), DeviceToken.created_at.desc())
        )
        user_device_ids = list(existing_ids_result.scalars().all())
        overflow_ids = user_device_ids[settings.FCM_MAX_DEVICES_PER_USER :]
        if overflow_ids:
            await db.execute(
                delete(DeviceToken).where(DeviceToken.id.in_(overflow_ids))
            )

        await db.commit()
        device_result = await db.execute(
            select(DeviceToken).where(DeviceToken.id == device_id)
        )
        return device_result.scalar_one()

    @staticmethod
    async def list_for_user(
        db: AsyncSession,
        user_id: UUID,
    ) -> list[DeviceToken]:
        result = await db.execute(
            select(DeviceToken)
            .where(DeviceToken.user_id == user_id)
            .order_by(DeviceToken.updated_at.desc(), DeviceToken.created_at.desc())
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_user_tokens(
        db: AsyncSession,
        user_id: UUID,
    ) -> list[DeviceToken]:
        result = await db.execute(
            select(DeviceToken).where(DeviceToken.user_id == user_id)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_tokens_for_active_users(
        db: AsyncSession,
        user_ids: list[UUID],
    ) -> list[DeviceToken]:
        if not user_ids:
            return []
        result = await db.execute(
            select(DeviceToken)
            .join(User, User.id == DeviceToken.user_id)
            .where(
                DeviceToken.user_id.in_(user_ids),
                User.is_active.is_(True),
                User.is_email_verified.is_(True),
            )
        )
        return list(result.scalars().all())

    @staticmethod
    async def reassign_session(
        db: AsyncSession,
        old_session_id: UUID,
        new_session_id: UUID,
    ) -> None:
        await db.execute(
            update(DeviceToken)
            .where(DeviceToken.session_id == old_session_id)
            .values(session_id=new_session_id)
        )
        await db.flush()

    @staticmethod
    async def delete_for_user(
        db: AsyncSession,
        device_id: UUID,
        user_id: UUID,
    ) -> bool:
        result = await db.execute(
            delete(DeviceToken)
            .where(
                DeviceToken.id == device_id,
                DeviceToken.user_id == user_id,
            )
            .returning(DeviceToken.id)
        )
        deleted = result.scalar_one_or_none()
        await db.commit()
        return deleted is not None

    @staticmethod
    async def delete_by_token_for_user(
        db: AsyncSession,
        fcm_token: str,
        user_id: UUID,
    ) -> bool:
        token_hash = DeviceTokenRepository.hash_token(fcm_token)
        result = await db.execute(
            delete(DeviceToken)
            .where(
                DeviceToken.token_hash == token_hash,
                DeviceToken.user_id == user_id,
            )
            .returning(DeviceToken.id)
        )
        deleted = result.scalar_one_or_none()
        await db.commit()
        return deleted is not None

    @staticmethod
    async def delete_by_session_ids(
        db: AsyncSession,
        session_ids: list[UUID],
    ) -> int:
        if not session_ids:
            return 0
        result = await db.execute(
            delete(DeviceToken).where(DeviceToken.session_id.in_(session_ids))
        )
        await db.flush()
        return result.rowcount or 0

    @staticmethod
    async def delete_all_for_user(
        db: AsyncSession,
        user_id: UUID,
    ) -> int:
        result = await db.execute(
            delete(DeviceToken).where(DeviceToken.user_id == user_id)
        )
        await db.flush()
        return result.rowcount or 0

    @staticmethod
    async def delete_by_tokens(
        db: AsyncSession,
        tokens: list[str],
    ) -> None:
        if not tokens:
            return
        token_hashes = [DeviceTokenRepository.hash_token(token) for token in tokens]
        await db.execute(
            delete(DeviceToken).where(DeviceToken.token_hash.in_(token_hashes))
        )
        await db.commit()
