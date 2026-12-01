import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.dependencies import get_current_user
from app.core.rate_limit import enforce_rate_limit
from app.database.dependencies import get_db
from app.managers.otp_manager import (
    OTPManager,
    OTPResendCooldown,
    OTPVerificationBusy,
)
from app.managers.presence_manager import PresenceManager
from app.managers.session_manager import SessionManager
from app.managers.user_manager import UserManager
from app.models.user import User
from app.schemas.auth import (
    LogoutRequest,
    RefreshRequest,
    RegistrationResponse,
    ResendVerificationRequest,
    TokenResponse,
    VerificationResponse,
    VerifyEmailRequest,
)
from app.schemas.session import SessionResponse
from app.schemas.user import UserCreate, UserLogin, UserResponse
from app.services.email_service import email_service

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


async def _send_verification_email_background(
    user_id: UUID,
    recipient: str,
    username: str,
    otp: str,
) -> None:
    try:
        await email_service.send_verification_otp(
            recipient=recipient,
            username=username,
            otp=otp,
        )
    except Exception:
        try:
            await OTPManager.cancel_issued_otp(user_id)
        except RedisError:
            logger.exception(
                "Could not clean up OTP state after background email failure"
            )
        logger.exception(
            "Background verification email could not be sent for user %s", user_id
        )


@router.post(
    "/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_user(
    payload: UserCreate,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    email = str(payload.email).strip().lower()
    await enforce_rate_limit(
        request,
        "register",
        limit=settings.RATE_LIMIT_REGISTER,
    )
    await enforce_rate_limit(
        request,
        "register-email",
        identity=email,
        limit=settings.RATE_LIMIT_REGISTER_EMAIL,
        window_seconds=3600,
    )

    try:
        OTPManager.validate_configuration()
        email_service.validate_configuration()
    except RuntimeError:
        logger.exception("Registration verification configuration is incomplete")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email verification service is temporarily unavailable.",
        ) from None

    try:
        user = await UserManager.create_user(
            db=db,
            username=payload.username,
            email=email,
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    try:
        otp = await OTPManager.issue_otp(user.id)
        await email_service.send_verification_otp(
            recipient=user.email,
            username=user.username,
            otp=otp,
        )
        logger.info("Registration verification email sent for user %s", user.id)
    except Exception:
        try:
            await OTPManager.cancel_issued_otp(user.id)
        except RedisError:
            logger.exception("Could not clean up OTP state after email failure")
        logger.exception("Registration verification email could not be sent")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Your account was created but the verification email could not "
                "be sent. Please use the resend-verification endpoint."
            ),
        ) from None

    return RegistrationResponse(
        message="Verification code sent to your email",
        verification_required=True,
    )


@router.post(
    "/verify-email",
    response_model=VerificationResponse,
)
async def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    email = str(payload.email).strip().lower()
    await enforce_rate_limit(
        request,
        "verify-email-ip",
        limit=settings.RATE_LIMIT_OTP_VERIFY,
    )
    await enforce_rate_limit(
        request,
        "verify-email-address",
        identity=email,
        limit=settings.RATE_LIMIT_OTP_VERIFY,
    )
    await enforce_rate_limit(
        request,
        "verify-email-address-hourly",
        identity=email,
        limit=settings.RATE_LIMIT_OTP_VERIFY * 3,
        window_seconds=3600,
    )

    user = await UserManager.get_user_by_email(db, email)
    # Release the read transaction before contacting Redis.
    await db.commit()
    if user is None or user.is_email_verified or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code",
        )

    try:
        valid = await OTPManager.verify_otp(user.id, payload.otp)
    except OTPVerificationBusy:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Verification is busy. Please try again.",
        ) from None
    except RedisError, RuntimeError:
        logger.exception("OTP service unavailable while verifying email")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Verification service temporarily unavailable",
        ) from None

    if not valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code",
        )

    try:
        user.is_email_verified = True
        await db.commit()
    except Exception:
        await db.rollback()
        try:
            await OTPManager.cancel_issued_otp(user.id)
        except RedisError:
            logger.exception("Could not clear OTP cooldown after database failure")
        logger.exception("Could not persist email verification")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not complete verification. Please request a new code.",
        ) from None

    return VerificationResponse(message="Email verified successfully")


@router.post(
    "/resend-verification",
    response_model=VerificationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    email = str(payload.email).strip().lower()
    await enforce_rate_limit(
        request,
        "resend-verification-ip",
        limit=settings.RATE_LIMIT_OTP_RESEND,
    )
    await enforce_rate_limit(
        request,
        "resend-verification-address",
        identity=email,
        limit=settings.RATE_LIMIT_OTP_RESEND,
    )
    await enforce_rate_limit(
        request,
        "resend-verification-address-hourly",
        identity=email,
        limit=settings.RATE_LIMIT_OTP_RESEND_HOURLY,
        window_seconds=3600,
    )

    try:
        OTPManager.validate_configuration()
        email_service.validate_configuration()
    except RuntimeError:
        logger.exception("Email verification configuration is incomplete")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Verification service temporarily unavailable",
        ) from None

    user = await UserManager.get_user_by_email(db, email)
    # Do not hold a database connection while sending email over SMTP.
    await db.commit()
    if user is not None and user.is_active and not user.is_email_verified:
        try:
            otp = await OTPManager.issue_otp(user.id)
        except OTPResendCooldown:
            # Keep the response indistinguishable from an unknown/verified account.
            return VerificationResponse(
                message="If verification is pending, a code will be sent when available."
            )
        except RedisError:
            logger.exception("Redis error while issuing a replacement OTP")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Verification service temporarily unavailable",
            ) from None
        except RuntimeError:
            logger.exception("OTP configuration is unavailable")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Verification service temporarily unavailable",
            ) from None

        background_tasks.add_task(
            _send_verification_email_background,
            user.id,
            user.email,
            user.username,
            otp,
        )

    return VerificationResponse(
        message="If verification is pending, a code will be sent to the registered email."
    )


@router.post(
    "/login",
    response_model=TokenResponse,
)
async def login_user(
    payload: UserLogin,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await enforce_rate_limit(
        request,
        "login-ip",
        limit=settings.RATE_LIMIT_LOGIN,
    )
    await enforce_rate_limit(
        request,
        "login-email",
        identity=str(payload.email).lower(),
        limit=settings.RATE_LIMIT_LOGIN,
    )
    user = await UserManager.authenticate_user(
        db=db,
        email=str(payload.email),
        password=payload.password,
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email before logging in",
        )

    access_token, refresh_token = await SessionManager.create_session(
        db=db,
        user_id=user.id,
    )

    await PresenceManager.record_user_active(user.id)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.get("/me", response_model=UserResponse)
async def get_my_profile(
    current_user: Annotated[User, Depends(get_current_user)],
):
    return current_user


@router.post(
    "/refresh",
    response_model=TokenResponse,
)
async def refresh_access_token(
    payload: RefreshRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await enforce_rate_limit(
        request,
        "refresh",
        limit=settings.RATE_LIMIT_REFRESH,
    )
    try:
        access_token, refresh_token = await SessionManager.rotate_refresh_token(
            db=db,
            refresh_token=payload.refresh_token,
        )

        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


@router.post("/logout")
async def logout_user(
    payload: LogoutRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    user_id = await SessionManager.logout(
        db=db,
        refresh_token=payload.refresh_token,
        fcm_token=payload.fcm_token,
    )
    if user_id:
        await PresenceManager.record_user_offline(user_id)

    return {"message": "Logged out successfully"}


@router.post("/logout-all")
async def logout_all_devices(
    current_user: Annotated[
        User,
        Depends(get_current_user),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    revoked_count = await SessionManager.logout_all(
        db=db,
        user_id=current_user.id,
    )
    await PresenceManager.record_user_offline(current_user.id)

    return {
        "message": "Logged out from all devices",
        "revoked_sessions": revoked_count,
    }


@router.get(
    "/sessions",
    response_model=list[SessionResponse],
)
async def get_my_sessions(
    current_user: Annotated[
        User,
        Depends(get_current_user),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await SessionManager.get_user_sessions(
        db=db,
        user_id=current_user.id,
    )


@router.delete("/sessions/{session_id}")
async def revoke_my_session(
    session_id: UUID,
    current_user: Annotated[
        User,
        Depends(get_current_user),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    revoked = await SessionManager.revoke_user_session(
        db=db,
        user_id=current_user.id,
        session_id=session_id,
    )

    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    return {"message": "Session revoked successfully"}
