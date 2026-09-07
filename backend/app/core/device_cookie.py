"""Helpers para la cookie de dispositivo persistente.

Reemplaza al hash de IP como mecanismo de identidad anonima: cada dispositivo
tiene una cookie `device_id` (uuid) que persiste 1 anio y viaja sola en el
request (httpOnly + Secure segun entorno + SameSite=Lax), sin exponerse al JS.

La cookie es la clave de reconocimiento del dispositivo; el hash de IP pasa a
ser solo una senal secundaria de abuso (ver Fase 1 del plan).

El flag `Secure` se resuelve con `cookie_secure_for_origin`:
False en dev (http localhost/LAN), True en prod (https).
"""

import uuid
from datetime import datetime, timedelta, timezone

from starlette.requests import Request
from starlette.responses import Response

from app.core.cookies import cookie_secure_for_origin

DEVICE_COOKIE_NAME = "device_id"
DEVICE_COOKIE_MAX_AGE = 365 * 24 * 60 * 60  # 1 anio en segundos


def get_device_id(request: Request) -> uuid.UUID | None:
    raw = request.cookies.get(DEVICE_COOKIE_NAME)
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError):
        return None


def set_device_cookie(
    response: Response, device_id: uuid.UUID, secure: bool | None = None
) -> None:
    """Setea la cookie de dispositivo persistente sobre la respuesta.

    `secure` se decide por esquema del frontend (ver `cookie_secure_for_origin`);
    si no se pasa, se usa el default del entorno (dev = http = False).
    """
    response.set_cookie(
        key=DEVICE_COOKIE_NAME,
        value=str(device_id),
        max_age=DEVICE_COOKIE_MAX_AGE,
        expires=datetime.now(timezone.utc) + timedelta(seconds=DEVICE_COOKIE_MAX_AGE),
        httponly=True,
        secure=cookie_secure_for_origin(None) if secure is None else secure,
        samesite="lax",
    )


def clear_device_cookie(response: Response, secure: bool | None = None) -> None:
    """Invalida la cookie de dispositivo en la respuesta."""
    response.delete_cookie(
        DEVICE_COOKIE_NAME,
        httponly=True,
        secure=cookie_secure_for_origin(None) if secure is None else secure,
        samesite="lax",
    )
