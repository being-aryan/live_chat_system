from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.auth import RefreshRequest, TokenResponse, VerifyEmailRequest, ResendVerificationRequest
from app.schemas.message import MessageCreate, MessageUpdate
from app.schemas.conversation import GroupConversationCreate, GroupNameUpdate
from app.schemas.notification import DeviceTokenRegister, DeviceTokenUnregister
from app.schemas.user import UserCreate, UserLogin


def test_message_content_normalization_and_validation():
    assert MessageCreate(content="  hello  ").content == "hello"
    assert MessageUpdate(content=" updated ").content == "updated"
    for value in ("   ", "x" * 5001):
        with pytest.raises(ValidationError):
            MessageCreate(content=value)


def test_auth_schemas_validate_and_default_token_type():
    assert TokenResponse(access_token="a", refresh_token="b").token_type == "bearer"
    with pytest.raises(ValidationError):
        RefreshRequest(refresh_token="short")
    with pytest.raises(ValidationError):
        VerifyEmailRequest(email="not-an-email", otp="123456")
    with pytest.raises(ValidationError):
        ResendVerificationRequest(email="not-an-email")


def test_group_schemas_trim_names_and_reject_duplicates_or_blank():
    first, second = uuid4(), uuid4()
    assert GroupConversationCreate(name="  Team  ", member_ids=[first]).name == "Team"
    assert GroupNameUpdate(name="  New name ").name == "New name"
    with pytest.raises(ValidationError):
        GroupConversationCreate(name="  ", member_ids=[first])
    with pytest.raises(ValidationError):
        GroupConversationCreate(name="Team", member_ids=[first, first])
    with pytest.raises(ValidationError):
        GroupNameUpdate(name=" ")


def test_device_token_schema_normalizes_and_validates_fields():
    token = "f" * 40

    model = DeviceTokenRegister(
        fcm_token=f" {token} ",
        platform="web",
        device_name=" Laptop ",
    )

    assert model.fcm_token == token
    assert model.device_name == "Laptop"

    # Exactly 20 characters is valid.
    minimum_token = DeviceTokenRegister(
        fcm_token="f" * 20,
        platform="web",
    )
    assert len(minimum_token.fcm_token) == 20

    invalid_cases = [
        {"fcm_token": "short", "platform": "web"},
        {"fcm_token": "f" * 40, "platform": "windows"},
        {"fcm_token": "f" * 19, "platform": "web"},
    ]

    for kwargs in invalid_cases:
        with pytest.raises(ValidationError):
            DeviceTokenRegister(**kwargs)


def test_user_schemas_reject_invalid_email_and_password():
    with pytest.raises(ValidationError):
        UserCreate(username="User", email="bad", password="StrongPassword123!")
    with pytest.raises(ValidationError):
        UserLogin(email="bad", password="x")
