"""Helpers para decidir la Secure/SameSite flag de las cookies y el origen del frontend.

En PRODUCCIÓN:
- Secure: SIEMPRE True (HTTPS obligatorio)
- SameSite: "none" si cross-site (dominio API ≠ dominio Frontend), "lax" si same-site

En DESARROLLO:
- Secure: según esquema del origen (https=True, http=False)
- SameSite: "lax" (compatibilidad localhost/LAN)
"""

from urllib.parse import urlparse

from starlette.requests import Request

from app.config import settings


def get_cookie_settings(request: Request) -> dict:
    """Configuración completa de cookies según entorno y origen.

    Retorna dict con: httponly, secure, samesite, path
    """
    is_prod = not settings.is_dev
    origin = get_request_origin(request)

    # Secure: en prod siempre True, en dev según origen
    if is_prod:
        secure = True
    else:
        if origin:
            try:
                parsed = urlparse(origin)
                if parsed.scheme == "https":
                    secure = True
                elif parsed.scheme == "http":
                    secure = False
                else:
                    secure = False
            except ValueError:
                secure = False
        else:
            secure = False

    # SameSite: en prod cross-site -> "none", sino "lax"
    if is_prod and _is_cross_site(request):
        samesite = "none"
    else:
        samesite = "lax"

    return {
        "httponly": True,
        "secure": secure,
        "samesite": samesite,
        "path": "/",
    }


def _is_cross_site(request: Request) -> bool:
    """Determina si el request es cross-site (dominio distinto API vs Frontend)."""
    api_host = request.url.netloc
    origin = get_request_origin(request)
    if not origin:
        return False
    try:
        frontend_host = urlparse(origin).netloc
        return api_host != frontend_host
    except ValueError:
        return False


# Alias para compatibilidad con código existente
def cookie_secure_for_origin(origin: str | None) -> bool:
    """DEPRECATED: Usar get_cookie_settings(request) en su lugar.

    Mantiene compatibilidad: en prod True, en dev según origen.
    """
    # EN PRODUCCIÓN: siempre secure, sin excepciones
    if not settings.is_dev:
        return True

    # En desarrollo: respetar esquema del origen para compatibilidad local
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