"""Helpers para la cookie de dispositivo persistente.

Reemplaza al hash de IP como mecanismo de identidad anonima: cada dispositivo
tiene una cookie `device_id` (uuid) que persiste 1 anio y viaja sola en el
request (httpOnly + Secure/SameSite según entorno), sin exponerse al JS.

La cookie es la clave de reconocimiento del dispositivo; el hash de IP pasa a
ser solo una senal secundaria de abuso (ver Fase 1 del plan).

La configuración de cookies (Secure/SameSite) se resuelve con `get_cookie_settings`:
- Prod: Secure=True, SameSite="none" (cross-site) o "lax" (same-site)
- Dev: Secure según origen, SameSite="lax"
"""

import uuid
from datetime import datetime, timedelta, timezone

from starlette.requests import Request
from starlette.responses import Response

from app.core.cookies import get_cookie_settings

DEVICE_COOKIE_NAME = "device_id"
DEVICE_COOKIE_MAX_AGE = 365 * 24 * 60 * 60  # 1 anio en segundos


def get_client_ip(request: Request) -> str | None:
    """Obtiene la IP real del cliente considerando proxies.

    Prioridad: X-Forwarded-For (primer valor) -> X-Real-IP -> client.host
    """
    # X-Forwarded-For puede tener múltiples IPs: "client, proxy1, proxy2"
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()

    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()

    if request.client:
        return request.client.host

    return None


def get_device_id(request: Request) -> uuid.UUID | None:
    raw = request.cookies.get(DEVICE_COOKIE_NAME)
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError):
        return None


def set_device_cookie(
    response: Response, device_id: uuid.UUID, request: Request | None = None
) -> None:
    """Setea la cookie de dispositivo persistente sobre la respuesta.

    Usa `get_cookie_settings(request)` para Secure/SameSite automáticos.
    """
    cookie_settings = get_cookie_settings(request) if request else {
        "httponly": True,
        "secure": True,
        "samesite": "lax",
        "path": "/",
    }
    cookie_settings.update({
        "max_age": DEVICE_COOKIE_MAX_AGE,
        "expires": datetime.now(timezone.utc) + timedelta(seconds=DEVICE_COOKIE_MAX_AGE),
    })
    response.set_cookie(
        key=DEVICE_COOKIE_NAME,
        value=str(device_id),
        **cookie_settings,
    )


def clear_device_cookie(response: Response, request: Request | None = None) -> None:
    """Invalida la cookie de dispositivo en la respuesta."""
    cookie_settings = get_cookie_settings(request) if request else {
        "httponly": True,
        "secure": True,
        "samesite": "lax",
        "path": "/",
    }
    response.delete_cookie(DEVICE_COOKIE_NAME, **cookie_settings)
