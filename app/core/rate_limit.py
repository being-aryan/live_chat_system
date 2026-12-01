import hashlib

from fastapi import HTTPException, Request, status
from redis.exceptions import RedisError

from app.config import settings
from app.database.redis import redis_client

RATE_LIMIT_SCRIPT = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return current
"""


def _extract_client_ip(request: Request) -> str:
    if settings.TRUST_PROXY_HEADERS:
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            first_ip = forwarded_for.split(",")[0].strip()
            if first_ip:
                return first_ip
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
    return request.client.host if request.client else "unknown"


async def enforce_rate_limit(
    request: Request,
    scope: str,
    identity: str | None = None,
    limit: int | None = None,
    window_seconds: int | None = None,
) -> None:
    subject = identity or _extract_client_ip(request)
    digest = hashlib.sha256(subject.lower().encode("utf-8")).hexdigest()
    key = f"rate-limit:{scope}:{digest}"
    maximum = settings.RATE_LIMIT_LOGIN if limit is None else limit
    window = (
        settings.RATE_LIMIT_WINDOW_SECONDS if window_seconds is None else window_seconds
    )

    try:
        count = await redis_client.eval(
            RATE_LIMIT_SCRIPT,
            1,
            key,
            window,
        )
        if count > maximum:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(window)},
            )
    except RedisError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiting service unavailable",
        ) from None
