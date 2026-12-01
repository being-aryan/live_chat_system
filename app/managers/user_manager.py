import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.security import hash_password, verify_password
from app.models.user import User
from app.repositories.user_repository import UserRepository


class UserManager:
    DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))

    @staticmethod
    def _is_expired_unverified(user: User | None, now: datetime) -> bool:
        if user is None or user.is_email_verified:
            return False
        cutoff = now - timedelta(hours=settings.UNVERIFIED_USER_EXPIRE_HOURS)
        created_at = user.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=UTC)
        return created_at <= cutoff

    @staticmethod
    async def create_user(
        db: AsyncSession,
        username: str,
        email: str,
        password: str,
    ) -> User:

        email = email.strip().lower()
        username = username.strip()
        now = datetime.now(UTC)

        existing_email = await UserRepository.get_by_email(
            db,
            email,
        )
        existing_username = await UserRepository.get_by_username(
            db,
            username,
        )

        reclaimable: list[User] = []
        for candidate in (existing_email, existing_username):
            if candidate is None:
                continue
            if not UserManager._is_expired_unverified(candidate, now):
                raise ValueError("Email or username is already registered")
            if candidate not in reclaimable:
                reclaimable.append(candidate)

        for stale_user in reclaimable:
            await db.delete(stale_user)
        if reclaimable:
            await db.flush()

        hashed_password = hash_password(password)

        user = User(
            username=username,
            email=email,
            password_hash=hashed_password,
            is_email_verified=False,
        )

        try:
            created_user = await UserRepository.create(
                db,
                user,
            )

            await db.commit()

            return created_user

        except IntegrityError:
            await db.rollback()
            raise ValueError("Email or username is already registered")

        except Exception:
            await db.rollback()
            raise

    @staticmethod
    async def get_user_by_email(
        db: AsyncSession,
        email: str,
    ) -> User | None:
        return await UserRepository.get_by_email(db, email.strip().lower())

    @staticmethod
    async def authenticate_user(
        db: AsyncSession,
        email: str,
        password: str,
    ) -> User | None:

        email = email.strip().lower()
        user = await UserRepository.get_by_email(
            db,
            email,
        )

        if user is None:
            verify_password(password, UserManager.DUMMY_PASSWORD_HASH)
            return None

        if not verify_password(
            password,
            user.password_hash,
        ):
            return None

        if not user.is_active:
            return None

        return user
