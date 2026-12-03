import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.auth.jwt_handler import decode_access_token
from app.core.device_cookie import get_client_ip

logger = logging.getLogger("app.requests")


def _resolve_user_id(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    token: str | None = None
    if auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()
    else:
        # Fase 1: el JWT tambien viaja en la cookie httpOnly
        token = request.cookies.get("access_token")
    if not token:
        return "anon"
    user_id = decode_access_token(token)
    if not user_id:
        return "anon"
    return f"user-{str(user_id)[:8]}"


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        ip = get_client_ip(request) or "-"
        logger.info(
            "%s %s -> %d  (%.0f ms)  ip=%s  user=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            ip,
            _resolve_user_id(request),
        )
        return response