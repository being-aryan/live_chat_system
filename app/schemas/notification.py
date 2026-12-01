from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_fcm_token(value: object) -> object:
    if not isinstance(value, str):
        return value
    normalized = value.strip()
    if not normalized:
        raise ValueError("FCM token cannot be empty")
    if any(ch.isspace() for ch in normalized):
        raise ValueError("FCM token cannot contain whitespace")
    return normalized


class DeviceTokenRegister(BaseModel):
    fcm_token: str = Field(min_length=20, max_length=4096)
    platform: str = Field(pattern=r"^(web|android|ios)$")
    device_name: str | None = Field(default=None, max_length=100)

    @field_validator("fcm_token", mode="before")
    @classmethod
    def normalize_token(cls, value: object) -> object:
        return _normalize_fcm_token(value)

    @field_validator("device_name", mode="before")
    @classmethod
    def normalize_device_name(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        return normalized or None


class DeviceTokenUnregister(BaseModel):
    fcm_token: str = Field(min_length=20, max_length=4096)

    @field_validator("fcm_token", mode="before")
    @classmethod
    def normalize_token(cls, value: object) -> object:
        return _normalize_fcm_token(value)


class DeviceTokenResponse(BaseModel):
    id: UUID
    platform: str
    device_name: str | None

    model_config = ConfigDict(from_attributes=True)
