
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from jwt.exceptions import InvalidTokenError

from app.config import settings
from app.core.jwt import create_access_token, decode_access_token


def test_valid_token():
    session_id = str(uuid4())

    token = create_access_token(
        "test-user-123",
        session_id,
    )

    payload = decode_access_token(token)

    assert payload["sub"] == "test-user-123"
    assert payload["type"] == "access"
    assert payload["sid"] == session_id


def test_modified_token():
    session_id = str(uuid4())

    token = create_access_token(
        "test-user-123",
        session_id,
    )

    header, payload, signature = token.split(".")
    modified_signature = (
        ("A" if signature[0] != "A" else "B")
        + signature[1:]
    )
    modified_token = f"{header}.{payload}.{modified_signature}"

    with pytest.raises(InvalidTokenError):
        decode_access_token(modified_token)


def test_wrong_secret():
    now = datetime.now(UTC)

    wrong_secret_token = jwt.encode(
        {
            "sub": "test-user-123",
            "sid": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=10),
            "type": "access",
        },
        "incorrect-secret-key-for-testing-123456",
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(wrong_secret_token)


def test_expired_token():
    now = datetime.now(UTC)

    expired_token = jwt.encode(
        {
            "sub": "test-user-123",
            "sid": str(uuid4()),
            "iat": now - timedelta(minutes=10),
            "exp": now - timedelta(minutes=5),
            "type": "access",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(expired_token)


def test_wrong_token_type():
    now = datetime.now(UTC)

    refresh_like_token = jwt.encode(
        {
            "sub": "test-user-123",
            "sid": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=10),
            "type": "refresh",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    with pytest.raises(InvalidTokenError):
        decode_access_token(refresh_like_token)
