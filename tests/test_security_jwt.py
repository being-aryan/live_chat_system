from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from jwt.exceptions import InvalidTokenError

from app.config import settings
from app.core.jwt import create_access_token, decode_access_token
from app.core.security import (
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)


def test_password_hash_round_trip():
    encoded = hash_password("Correct-Horse-Battery-9!")
    assert encoded != "Correct-Horse-Battery-9!"
    assert verify_password("Correct-Horse-Battery-9!", encoded)
    assert not verify_password("wrong-password", encoded)


def test_refresh_token_is_random_and_hash_is_one_way():
    first, second = generate_refresh_token(), generate_refresh_token()
    assert first != second
    assert hash_refresh_token(first) == hash_refresh_token(first)
    assert hash_refresh_token(first) != first
    assert hash_refresh_token(first) != hash_refresh_token(second)


def test_access_token_round_trip_has_required_claims():
    user_id, session_id = uuid4(), uuid4()
    payload = decode_access_token(create_access_token(str(user_id), session_id))
    assert payload["sub"] == str(user_id)
    assert payload["sid"] == str(session_id)
    assert payload["type"] == "access"
    assert "iat" in payload and "exp" in payload


@pytest.mark.parametrize("claim", ["refresh", "id", ""])
def test_decode_rejects_non_access_token_type(claim):
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "sid": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "type": claim,
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_decode_rejects_invalid_session_uuid():
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(uuid4()),
            "sid": "not-a-uuid",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "type": "access",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_decode_rejects_expired_and_tampered_tokens():
    now = datetime.now(UTC)
    expired = jwt.encode(
        {
            "sub": str(uuid4()),
            "sid": str(uuid4()),
            "iat": now - timedelta(hours=1),
            "exp": now - timedelta(minutes=1),
            "type": "access",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(expired)
    valid = create_access_token(str(uuid4()), uuid4())
    with pytest.raises(InvalidTokenError):
        decode_access_token(valid + "tampered")
