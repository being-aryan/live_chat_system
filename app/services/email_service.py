import asyncio
import base64
import logging
import threading
from email.message import EmailMessage
from email.utils import formataddr
from html import escape

import httplib2
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.config import settings

logger = logging.getLogger(__name__)

GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


class EmailService:
    _credentials: Credentials | None = None
    _credentials_config: tuple[str, str, str] | None = None
    _credentials_lock = threading.Lock()

    @staticmethod
    def _sanitize_header(value: str) -> str:
        return value.replace("\r", " ").replace("\n", " ").strip()

    @staticmethod
    def _mask_email(email: str) -> str:
        local, sep, domain = email.partition("@")

        if not sep:
            return "***"

        prefix = local[:2] if len(local) > 2 else local[:1]
        return f"{prefix}***@{domain}"

    @staticmethod
    def validate_configuration() -> tuple[str, str, str, str]:
        client_id = settings.GOOGLE_CLIENT_ID.strip()
        client_secret = settings.GOOGLE_CLIENT_SECRET.strip()
        refresh_token = settings.GOOGLE_REFRESH_TOKEN.strip()
        sender = settings.GOOGLE_SENDER_EMAIL.strip()

        if not all((client_id, client_secret, refresh_token, sender)):
            raise RuntimeError("Gmail API OAuth configuration is incomplete")

        if "@" not in sender:
            raise RuntimeError("GOOGLE_SENDER_EMAIL is invalid")

        return client_id, client_secret, refresh_token, sender

    @classmethod
    def _create_credentials(
        cls,
        client_id: str,
        client_secret: str,
        refresh_token: str,
    ) -> Credentials:
        current_config = (
            client_id,
            client_secret,
            refresh_token,
        )

        with cls._credentials_lock:
            if cls._credentials is None or cls._credentials_config != current_config:
                cls._credentials = Credentials(
                    token=None,
                    refresh_token=refresh_token,
                    token_uri="https://oauth2.googleapis.com/token",
                    client_id=client_id,
                    client_secret=client_secret,
                    scopes=[GMAIL_SEND_SCOPE],
                )

                cls._credentials_config = current_config

                logger.info("Google OAuth credentials initialized or rotated")

            credentials = cls._credentials

            if not credentials.valid:
                credentials.refresh(Request())

                logger.info("Google OAuth access token refreshed")

            return credentials

    @staticmethod
    def _send_email_sync(
        recipient: str,
        subject: str,
        text_body: str,
        html_body: str | None,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        sender: str,
    ) -> str:
        credentials = EmailService._create_credentials(
            client_id=client_id,
            client_secret=client_secret,
            refresh_token=refresh_token,
        )

        message = EmailMessage()

        from_name = EmailService._sanitize_header(settings.EMAIL_FROM_NAME)

        message["From"] = formataddr(
            (
                from_name,
                EmailService._sanitize_header(sender),
            )
        )

        message["To"] = EmailService._sanitize_header(recipient)
        message["Subject"] = EmailService._sanitize_header(subject)

        message.set_content(text_body)

        if html_body:
            message.add_alternative(
                html_body,
                subtype="html",
            )

        encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")

        http = httplib2.Http(timeout=settings.GMAIL_API_TIMEOUT_SECONDS)

        authorized_http = AuthorizedHttp(
            credentials,
            http=http,
        )

        service = build(
            "gmail",
            "v1",
            http=authorized_http,
            cache_discovery=False,
        )

        response = (
            service.users()
            .messages()
            .send(
                userId="me",
                body={"raw": encoded_message},
            )
            .execute()
        )

        return response["id"]

    async def send_email(
        self,
        recipient: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
    ) -> None:
        client_id, client_secret, refresh_token, sender = self.validate_configuration()

        recipient = self._sanitize_header(recipient)

        if not recipient or "@" not in recipient:
            raise ValueError("Invalid recipient email address")

        try:
            message_id = await asyncio.to_thread(
                self._send_email_sync,
                recipient,
                subject,
                text_body,
                html_body,
                client_id,
                client_secret,
                refresh_token,
                sender,
            )

        except RefreshError:
            logger.exception(
                "Google OAuth token refresh failed for recipient %s",
                self._mask_email(recipient),
            )
            raise

        except HttpError:
            logger.exception(
                "Gmail API request failed for recipient %s",
                self._mask_email(recipient),
            )
            raise

        except TimeoutError, httplib2.HttpLib2Error:
            logger.exception(
                "Gmail API network or timeout error for recipient %s",
                self._mask_email(recipient),
            )
            raise

        logger.info(
            "Email accepted by Gmail API for recipient %s (message_id=%s)",
            self._mask_email(recipient),
            message_id,
        )

    async def send_verification_otp(
        self,
        recipient: str,
        username: str,
        otp: str,
    ) -> None:
        safe_username = escape(username)

        subject = "Verify your Live Chat account"

        text_body = (
            f"Hi {username},\n\n"
            f"Your email verification code is {otp}.\n"
            f"It expires in {settings.OTP_TTL_SECONDS // 60} minutes.\n\n"
            "If you did not create this account, you can ignore this email."
        )

        html_body = f"""\
        <!doctype html>
        <html lang="en">
          <body style="font-family:Arial,sans-serif;color:#222;line-height:1.5">
            <h2>Verify your email address</h2>
            <p>Hi {safe_username},</p>
            <p>Use the verification code below to verify your Live Chat account:</p>
            <p style="font-size:30px;font-weight:700;letter-spacing:8px">{otp}</p>
            <p>This code expires in {settings.OTP_TTL_SECONDS // 60} minutes.</p>
            <p>If you did not create this account, you can ignore this email.</p>
          </body>
        </html>
        """

        await self.send_email(
            recipient=recipient,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )


email_service = EmailService()
