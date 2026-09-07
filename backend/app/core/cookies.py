"""Helpers para decidir la Secure flag de las cookies y el origen del frontend.

El flag `Secure` de cada cookie debe coincidir con el esquema que la va a
consumir: https => True (produccion), http => False (dev localhost/LAN).
El origen del request (header Origin/Referer) dice con que esquema se abrio
el frontend; si no viene, usamos el default del entorno (dev = http = False).
"""

from urllib.parse import urlparse

from starlette.requests import Request

from app.config import settings


def cookie_secure_for_origin(origin: str | None) -> bool:
    """Secure flag segun el esquema del frontend que origina el request.

    - `https://...` => True (la cookie va cifrada en prod)
    - `http://...` => False (dev localhost / LAN)
    - sin origin => default del entorno (`cookie_secure_default`)
    """
    if origin:
        try:
            parsed = urlparse(origin)
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.scheme == "https":
                return True
            if parsed.scheme == "http":
                return False
    return settings.cookie_secure_default


def get_request_origin(request: Request) -> str | None:
    """Origen del frontend que hizo el request: header `Origin` o `Referer`."""
    origin = request.headers.get("origin")
    if origin:
        return origin
    referer = request.headers.get("referer")
    if not referer:
        return None
    try:
        parsed = urlparse(referer)
        return f"{parsed.scheme}://{parsed.netloc}"
    except ValueError:
        return None


def is_allowed_frontend_origin(origin: str | None) -> bool:
    """Valida un origen como destino valido de redirect post-OAuth.

    En prod solo se aceptan los origenes de `CORS_ORIGINS` + `FRONTEND_URL`.
    En dev, ademas, cualquier `http://HOST:3000|3001` (localhost o IP de la LAN).
    """
    if not origin:
        return False

    allowed = {a for a in settings.CORS_ORIGINS.split(",") if a}
    allowed.add(settings.FRONTEND_URL)
    normalized = {a.rstrip("/") for a in allowed}
    if origin.rstrip("/") in normalized:
        return True

    if settings.is_dev:
        try:
            parsed = urlparse(origin)
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme == "http" and parsed.hostname:
            return port in (3000, 3001)
    return False