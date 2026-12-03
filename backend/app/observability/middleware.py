"""Middleware ASGI puro de observabilidad.

Reemplaza a `BaseHTTPMiddleware` (que se lleva mal con streams y solo mide el
tiempo hasta los headers). Intercepta `send` y loguea/metrica recien en el
ultimo chunk (`more_body=False`), por lo que la duracion refleja el stream SSE
completo.

Responsabilidades:
- Generar/propagar `X-Request-ID` (header entrante o UUID nuevo).
- Setear el request-id en el contexto para todos los logs del request.
- Log estructurado con metodo, ruta, status, duracion, IP y usuario.
- Metricas HTTP (contador, histograma de duracion, gauge en curso).
"""

import logging
import re
import time
import uuid
from http.cookies import SimpleCookie

from starlette.datastructures import MutableHeaders

from app.auth.jwt_handler import decode_access_token
from app.observability import metrics
from app.observability.context import reset_request_id, set_request_id

logger = logging.getLogger("app.requests")

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_INT_SEGMENT_RE = re.compile(r"/\d+(?=/|$)")


def _headers_dict(scope) -> dict[str, str]:
    return {
        key.decode("latin-1").lower(): value.decode("latin-1")
        for key, value in scope.get("headers", [])
    }


def _client_ip(scope, headers: dict[str, str]) -> str:
    forwarded = headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    client = scope.get("client")
    if client:
        return client[0]
    return "-"


def _resolve_user_id(scope, headers: dict[str, str]) -> str:
    token = None
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()
    else:
        # Fase 1: el JWT tambien viaja en la cookie httpOnly
        cookie_header = headers.get("cookie")
        if cookie_header:
            cookie = SimpleCookie()
            try:
                cookie.load(cookie_header)
                token = cookie.get("access_token").value if cookie.get("access_token") else None
            except Exception:
                token = None
    if not token:
        return "anon"
    user_id = decode_access_token(token)
    if not user_id:
        return "anon"
    return f"user-{str(user_id)[:8]}"


def _normalize_path(path: str) -> str:
    """Reduce cardinalidad de labels: reemplaza UUIDs e IDs numericos."""
    normalized = _UUID_RE.sub("{id}", path)
    normalized = _INT_SEGMENT_RE.sub("/{id}", normalized)
    return normalized


class ObservabilityMiddleware:
    """Middleware ASGI puro (sin BaseHTTPMiddleware)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = _headers_dict(scope)
        incoming_request_id = headers.get("x-request-id", "").strip()
        request_id = incoming_request_id or uuid.uuid4().hex
        token = set_request_id(request_id)

        method = scope.get("method", "-")
        path = scope.get("path", "/")
        route = _normalize_path(path)
        ip = _client_ip(scope, headers)
        start = time.perf_counter()

        state = {"status": 500, "logged": False}

        def log_request() -> None:
            if state["logged"]:
                return
            state["logged"] = True

            status = state["status"]
            duration_ms = (time.perf_counter() - start) * 1000.0
            try:
                user = _resolve_user_id(scope, headers)
            except Exception:  # noqa: BLE001 - nunca romper el request por logging
                user = "anon"

            metrics.http_requests_total.inc(method=method, route=route, status=str(status))
            metrics.http_request_duration_seconds.observe(
                duration_ms / 1000.0, method=method, route=route
            )
            logger.info(
                "%s %s -> %s (%.0f ms)",
                method,
                path,
                status,
                duration_ms,
                extra={
                    "event": "http_request",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "route": route,
                    "status": status,
                    "duration_ms": round(duration_ms, 1),
                    "ip": ip,
                    "user": user,
                },
            )

        async def send_wrapper(message) -> None:
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                response_headers = MutableHeaders(scope=message)
                response_headers["x-request-id"] = request_id
            elif message["type"] == "http.response.body":
                # Ultimo chunk => el stream (SSE) termino realmente.
                if not message.get("more_body", False):
                    log_request()
            await send(message)

        metrics.http_requests_in_progress.inc()
        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            log_request()
            raise
        finally:
            metrics.http_requests_in_progress.dec()
            # Cubre desconexiones/errores donde no llego el ultimo body chunk.
            log_request()
            reset_request_id(token)
