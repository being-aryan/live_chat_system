import logging
import os
from typing import Any

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_BACKEND_URL = os.getenv("BACKEND_API_URL", "http://127.0.0.1:8000").rstrip("/")
API_V1_PREFIX = f"{DEFAULT_BACKEND_URL}/api/v1"


class APIError(Exception):
    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = self._format_detail(detail)
        super().__init__(str(self.detail))

    @staticmethod
    def _format_detail(detail: Any) -> str:
        if isinstance(detail, list):
            messages = []
            for item in detail:
                if isinstance(item, dict):
                    location = ".".join(str(part) for part in item.get("loc", []))
                    message = item.get("msg", "Invalid value")
                    messages.append(
                        f"{location}: {message}" if location else str(message)
                    )
                else:
                    messages.append(str(item))
            return "\n".join(messages)
        if isinstance(detail, dict):
            nested = detail.get("detail")
            if nested is not None:
                return APIError._format_detail(nested)
            return "; ".join(f"{key}: {value}" for key, value in detail.items())
        return str(detail)


class ChatAPIClient:
    def __init__(
        self,
        base_url: str = API_V1_PREFIX,
        access_token: str | None = None,
        refresh_token: str | None = None,
        on_tokens_refreshed: Any | None = None,
        on_auth_expired: Any | None = None,
        timeout: float = 10.0,
        refresh_lock: Any | None = None,
        get_latest_tokens: Any | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.on_tokens_refreshed = on_tokens_refreshed
        self.on_auth_expired = on_auth_expired
        self.timeout = timeout
        self.refresh_lock = refresh_lock
        self.get_latest_tokens = get_latest_tokens

    def _request(self, method: str, endpoint: str, **kwargs: Any) -> Any:
        # This is an internal control flag, never an httpx.request() argument.
        is_retry = bool(kwargs.pop("_is_retry", False))
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        headers = {"Accept": "application/json"}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        headers.update(kwargs.pop("headers", {}))

        try:
            response = httpx.request(
                method=method,
                url=url,
                headers=headers,
                timeout=self.timeout,
                **kwargs,
            )
        except httpx.ConnectError:
            raise APIError(503, "Backend server is offline or unreachable.")
        except httpx.TimeoutException:
            raise APIError(408, "Request timed out connecting to backend.")
        except httpx.RequestError as exc:
            raise APIError(500, f"Network error: {exc!s}") from exc

        # Handle automatic token refresh on 401 Unauthorized only for authenticated requests.
        had_auth = bool(self.access_token or self.refresh_token)
        if response.status_code == 401 and had_auth:
            if self.refresh_token and not is_retry and self._attempt_token_refresh():
                headers["Authorization"] = f"Bearer {self.access_token}"
                return self._request(
                    method,
                    endpoint,
                    headers=headers,
                    _is_retry=True,
                    **kwargs,
                )
            self._clear_authentication()

        try:
            data = response.json()
        except ValueError:
            data = response.text

        if not response.is_success:
            detail = data.get("detail", data) if isinstance(data, dict) else str(data)
            raise APIError(response.status_code, detail)

        return data

    def _clear_authentication(self) -> None:
        self.access_token = None
        self.refresh_token = None
        if self.on_auth_expired:
            self.on_auth_expired()

    def _attempt_token_refresh(self) -> bool:
        if not self.refresh_token:
            return False

        def _do_refresh() -> bool:
            if self.get_latest_tokens:
                latest_access, latest_refresh = self.get_latest_tokens()
                if latest_refresh and latest_refresh != self.refresh_token:
                    # Another concurrent request already rotated the tokens.
                    self.access_token = latest_access
                    self.refresh_token = latest_refresh
                    return True
            try:
                res = httpx.post(
                    f"{self.base_url}/auth/refresh",
                    json={"refresh_token": self.refresh_token},
                    timeout=5.0,
                )
                if res.is_success:
                    tokens = res.json()
                    self.access_token = tokens["access_token"]
                    self.refresh_token = tokens["refresh_token"]
                    if self.on_tokens_refreshed:
                        self.on_tokens_refreshed(self.access_token, self.refresh_token)
                    return True
            except (httpx.RequestError, ValueError, KeyError, APIError):
                logger.warning("Access-token refresh failed", exc_info=True)
            return False

        if self.refresh_lock is not None:
            with self.refresh_lock:
                return _do_refresh()
        return _do_refresh()

    # ---------------- Auth Endpoints ----------------
    def register(self, username: str, email: str, password: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/auth/register",
            json={"username": username, "email": email, "password": password},
        )

    def verify_email(self, email: str, otp: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/auth/verify-email",
            json={"email": email, "otp": otp},
        )

    def resend_verification(self, email: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/auth/resend-verification",
            json={"email": email},
        )

    def login(self, email: str, password: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/auth/login",
            json={"email": email, "password": password},
        )

    def get_me(self) -> dict[str, Any]:
        return self._request("GET", "/auth/me")

    def logout(self, refresh_token: str, fcm_token: str | None = None) -> None:
        payload: dict[str, Any] = {"refresh_token": refresh_token}
        if fcm_token:
            payload["fcm_token"] = fcm_token
        try:
            self._request("POST", "/auth/logout", json=payload)
        except APIError:
            logger.warning("Logout request failed", exc_info=True)

    # ---------------- Notification Device Endpoints ----------------
    def list_devices(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/notifications/devices")
        return data if isinstance(data, list) else []

    def register_device(
        self,
        fcm_token: str,
        platform: str = "web",
        device_name: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "fcm_token": fcm_token,
            "platform": platform,
        }
        if device_name:
            payload["device_name"] = device_name
        return self._request("POST", "/notifications/devices", json=payload)

    def unregister_device(self, device_id: str) -> None:
        self._request("DELETE", f"/notifications/devices/{device_id}")

    def unregister_device_by_token(self, fcm_token: str) -> None:
        self._request(
            "POST",
            "/notifications/devices/unregister",
            json={"fcm_token": fcm_token},
        )

    # ---------------- User Endpoints & Presence ----------------
    def search_users(self, query: str, limit: int = 15) -> list[dict[str, Any]]:
        return self._request(
            "GET",
            "/users/search",
            params={"q": query, "limit": limit},
        )

    def get_user_by_id(self, user_id: str) -> dict[str, Any]:
        return self._request("GET", f"/users/{user_id}")

    def get_presence(self, user_id: str) -> dict[str, Any]:
        try:
            return self._request("GET", f"/users/{user_id}/presence")
        except APIError:
            logger.warning(
                "Could not retrieve presence for user %s", user_id, exc_info=True
            )
            return {"user_id": user_id, "is_online": False, "last_seen": None}

    def heartbeat(self) -> None:
        try:
            self._request("POST", "/users/heartbeat")
        except APIError:
            logger.warning("Heartbeat request failed", exc_info=True)

    # ---------------- Conversation Endpoints ----------------
    def get_inbox(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/conversations/inbox")
        return data.get("conversations", []) if isinstance(data, dict) else []

    def get_conversation_details(self, conversation_id: str) -> dict[str, Any]:
        return self._request("GET", f"/conversations/{conversation_id}")

    def create_direct_conversation(self, other_user_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/conversations/direct",
            json={"other_user_id": other_user_id},
        )

    def create_group_conversation(
        self, name: str, member_ids: list[str]
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/conversations/groups",
            json={"name": name, "member_ids": member_ids},
        )

    def rename_group(self, conversation_id: str, new_name: str) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/conversations/{conversation_id}/group-name",
            json={"name": new_name},
        )

    def add_group_member(self, conversation_id: str, user_id: str) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/conversations/{conversation_id}/members",
            json={"user_id": user_id},
        )

    def remove_group_member(self, conversation_id: str, user_id: str) -> dict[str, Any]:
        return self._request(
            "DELETE",
            f"/conversations/{conversation_id}/members/{user_id}",
        )

    def leave_group(self, conversation_id: str) -> dict[str, Any]:
        return self._request("POST", f"/conversations/{conversation_id}/leave")

    # ---------------- Message Endpoints ----------------
    def get_messages(
        self,
        conversation_id: str,
        limit: int = 50,
        before_created_at: str | None = None,
        before_id: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if before_created_at and before_id:
            params["before_created_at"] = before_created_at
            params["before_id"] = before_id
        return self._request(
            "GET", f"/conversations/{conversation_id}/messages", params=params
        )

    def update_message(self, message_id: str, content: str) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/conversations/messages/{message_id}",
            json={"content": content},
        )

    def delete_message(self, message_id: str) -> dict[str, Any]:
        return self._request("DELETE", f"/conversations/messages/{message_id}")

    def send_message(self, conversation_id: str, content: str) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/conversations/{conversation_id}/messages",
            json={"content": content},
        )

    def mark_conversation_read(
        self, conversation_id: str, last_read_message_id: str
    ) -> None:
        try:
            self._request(
                "POST",
                f"/conversations/{conversation_id}/read",
                json={"last_read_message_id": last_read_message_id},
            )
        except APIError:
            try:
                self._request(
                    "PATCH",
                    f"/conversations/messages/{last_read_message_id}/read",
                )
            except APIError:
                logger.warning(
                    "Could not mark message as read using fallback endpoint",
                    exc_info=True,
                )

    def get_message_receipts(self, message_id: str) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/conversations/messages/{message_id}/receipts",
        )

    def mark_message_delivered(self, message_id: str) -> None:
        try:
            self._request(
                "PATCH",
                f"/conversations/messages/{message_id}/delivered",
            )
        except APIError:
            logger.warning(
                "Could not mark message %s as delivered", message_id, exc_info=True
            )

    # ---------------- Typing Indicators ----------------
    def set_typing(self, conversation_id: str, is_typing: bool = True) -> None:
        try:
            self._request(
                "POST",
                f"/conversations/{conversation_id}/typing",
                json={"is_typing": is_typing},
            )
        except APIError:
            logger.warning(
                "Could not update typing status for conversation %s",
                conversation_id,
                exc_info=True,
            )

    def get_typing(self, conversation_id: str) -> list[str]:
        try:
            data = self._request("GET", f"/conversations/{conversation_id}/typing")
            return data.get("typing_users", []) if isinstance(data, dict) else []
        except APIError:
            logger.warning(
                "Could not retrieve typing users for conversation %s",
                conversation_id,
                exc_info=True,
            )
            return []
