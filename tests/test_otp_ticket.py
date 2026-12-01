from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.managers.otp_manager import OTPManager
from app.managers.websocket_ticket_manager import WebSocketTicketManager


def test_otp_is_six_digits_and_hash_is_user_bound():
    user_a, user_b = uuid4(), uuid4()
    otp = OTPManager.generate_otp()
    assert len(otp) == 6 and otp.isdigit()
    assert OTPManager.hash_otp(otp, user_a) != OTPManager.hash_otp(otp, user_b)
    assert OTPManager.hash_otp(otp, user_a) == OTPManager.hash_otp(otp, user_a)


def test_otp_hash_changes_when_code_changes():
    user_id = uuid4()
    assert OTPManager.hash_otp("123456", user_id) != OTPManager.hash_otp(
        "123457", user_id
    )


def test_otp_keys_are_namespaced_by_user():
    user_id = uuid4()
    assert OTPManager._otp_key(user_id).endswith(str(user_id))
    assert OTPManager._cooldown_key(user_id).endswith(str(user_id))
    assert OTPManager._otp_key(user_id) != OTPManager._cooldown_key(user_id)


def test_otp_configuration_requires_long_secret(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "OTP_SECRET_KEY", "too-short")
    with pytest.raises(RuntimeError):
        OTPManager.validate_configuration()


def test_ticket_key_hashes_ticket_and_is_namespaced():
    ticket = "one-time-ticket-value"
    key = WebSocketTicketManager._get_ticket_key(ticket)
    assert key.startswith(WebSocketTicketManager.TICKET_PREFIX)
    assert ticket not in key
    assert key == WebSocketTicketManager._get_ticket_key(ticket)
    assert key != WebSocketTicketManager._get_ticket_key("another-ticket")


@pytest.mark.asyncio
async def test_consume_empty_ticket_returns_none():
    assert await WebSocketTicketManager.consume_ticket("") is None


@pytest.mark.asyncio
async def test_consume_ticket_returns_none_for_missing_ticket():
    with patch(
        "app.managers.websocket_ticket_manager.redis_client.getdel",
        new=AsyncMock(return_value=None),
    ):
        assert await WebSocketTicketManager.consume_ticket("missing") is None
