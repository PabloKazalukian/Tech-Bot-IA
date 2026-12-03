"""Protección CSRF usando patrón Double-Submit Cookie.

El token CSRF se genera por el servidor y se envía en:
1. Cookie httpOnly (CSRF_COOKIE)
2. Header personalizado (X-CSRF-Token) que el frontend debe enviar en requests state-changing

Esto protege contra CSRF incluso con SameSite=None en cross-site.
"""

import secrets
from typing import Optional

from starlette.requests import Request
from starlette.responses import Response

from app.config import settings
from app.core.cookies import get_request_origin

CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
CSRF_COOKIE_MAX_AGE = 3600  # 1 hora


def generate_csrf_token() -> str:
    """Genera un token CSRF criptográficamente seguro."""
    return secrets.token_urlsafe(32)


def _is_cross_site(request: Request) -> bool:
    """Determina si el request es cross-site (dominio distinto API vs Frontend)."""
    api_host = request.url.netloc
    origin = get_request_origin(request)
    if not origin:
        return False
    try:
        from urllib.parse import urlparse
        frontend_host = urlparse(origin).netloc
        return api_host != frontend_host
    except ValueError:
        return False


def get_cookie_samesite(request: Request) -> str:
    """Determina el valor SameSite según entorno y si es cross-site.

    - Producción + cross-site: "none" (requiere Secure=True)
    - Producción + same-site: "lax"
    - Desarrollo: "lax" (compatibilidad localhost/LAN)
    """
    if not settings.is_dev and _is_cross_site(request):
        return "none"
    return "lax"


def get_cookie_settings(request: Request) -> dict:
    """Configuración completa de cookies según entorno y origen.

    Retorna dict con: httponly, secure, samesite, path, max_age
    """
    is_prod = not settings.is_dev
    origin = get_request_origin(request)

    # Secure: en prod siempre True, en dev según origen
    if is_prod:
        secure = True
    else:
        if origin:
            try:
                from urllib.parse import urlparse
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

    samesite = get_cookie_samesite(request)

    return {
        "httponly": True,
        "secure": secure,
        "samesite": samesite,
        "path": "/",
    }


def set_csrf_cookie(response: Response, request: Request) -> str:
    """Setea cookie CSRF y retorna el token generado."""
    token = generate_csrf_token()
    cookie_settings = get_cookie_settings(request)
    cookie_settings.update({"max_age": CSRF_COOKIE_MAX_AGE})
    response.set_cookie(CSRF_COOKIE_NAME, token, **cookie_settings)
    # Guardar en request.state para uso inmediato en la respuesta
    request.state.csrf_token = token
    return token


def get_csrf_token_from_request(request: Request) -> Optional[str]:
    """Obtiene el token CSRF del request (cookie o header)."""
    # Prioridad: header > cookie
    header_token = request.headers.get(CSRF_HEADER_NAME)
    if header_token:
        return header_token
    return request.cookies.get(CSRF_COOKIE_NAME)


async def verify_csrf(request: Request) -> None:
    """Verifica CSRF en requests state-changing (POST/PUT/DELETE/PATCH).

    Lanza HTTPException 403 si falla la verificación.
    """
    # Métodos seguros no requieren CSRF
    if request.method in ("GET", "HEAD", "OPTIONS", "TRACE"):
        return

    # En desarrollo, ser más permisivos para testing
    if settings.is_dev:
        return

    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)

    if not cookie_token or not header_token:
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF token requerido (cookie y header X-CSRF-Token)",
        )

    if not secrets.compare_digest(cookie_token, header_token):
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF token inválido",
        )


def get_csrf_token_for_frontend(request: Request) -> str:
    """Obtiene o genera token CSRF para enviar al frontend en respuesta inicial.

    Útil para endpoints que inician sesión (login, register, anonymous) donde
    el frontend necesita el token para requests subsiguientes.
    """
    # Si ya hay token en cookie, usarlo
    existing = request.cookies.get(CSRF_COOKIE_NAME)
    if existing:
        return existing
    # Generar uno nuevo (se seteará en la respuesta via set_csrf_cookie)
    return generate_csrf_token()