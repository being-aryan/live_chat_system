import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.dependencies import get_current_auth, get_current_user
from app.core.rate_limit import enforce_rate_limit
from app.database.dependencies import get_db
from app.models.user import User
from app.schemas.notification import (
    DeviceTokenRegister,
    DeviceTokenResponse,
    DeviceTokenUnregister,
)
from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get(
    "/devices",
    response_model=list[DeviceTokenResponse],
)
async def list_devices(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    devices = await NotificationService.list_devices(db=db, user_id=current_user.id)
    return [DeviceTokenResponse.model_validate(device) for device in devices]


@router.post(
    "/devices",
    response_model=DeviceTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_device(
    payload: DeviceTokenRegister,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    auth: Annotated[tuple[User, UUID], Depends(get_current_auth)],
):
    current_user, session_id = auth
    await enforce_rate_limit(
        request,
        "device-register",
        identity=str(current_user.id),
        limit=settings.RATE_LIMIT_DEVICE_REGISTER,
    )
    try:
        device = await NotificationService.register_device(
            db=db,
            user_id=current_user.id,
            fcm_token=payload.fcm_token,
            platform=payload.platform,
            device_name=payload.device_name,
            session_id=session_id,
        )
        return DeviceTokenResponse.model_validate(device)
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Device registration failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not register notification device",
        ) from None


@router.post(
    "/devices/unregister",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def unregister_device_by_token(
    payload: DeviceTokenUnregister,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    await enforce_rate_limit(
        request,
        "device-unregister",
        identity=str(current_user.id),
        limit=settings.RATE_LIMIT_DEVICE_REGISTER,
    )
    try:
        removed = await NotificationService.remove_device_by_token(
            db, payload.fcm_token, current_user.id
        )
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Device removal by token failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not remove notification device",
        ) from None

    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification device not found",
        )


@router.delete(
    "/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def unregister_device(
    device_id: UUID,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
) -> None:
    await enforce_rate_limit(
        request,
        "device-unregister",
        identity=str(current_user.id),
        limit=settings.RATE_LIMIT_DEVICE_REGISTER,
    )
    try:
        removed = await NotificationService.remove_device(
            db, device_id, current_user.id
        )
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Device removal failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not remove notification device",
        ) from None

    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification device not found",
        )
