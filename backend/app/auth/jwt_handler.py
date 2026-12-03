import uuid
from datetime import datetime, timedelta, timezone

import jwt
from jwt.exceptions import PyJWTError

from app.config import settings


# Constantes de expiración (sobreescritas por settings en producción)
ACCESS_TOKEN_EXPIRE = timedelta(minutes=settings.JWT_ACCESS_EXPIRE_MINUTES)
REFRESH_TOKEN_EXPIRE = timedelta(days=settings.JWT_REFRESH_EXPIRE_DAYS)


def create_access_token(user_id: uuid.UUID) -> str:
    """Crea un access token JWT de corta duración (default 15 min)."""
    expire = datetime.now(timezone.utc) + ACCESS_TOKEN_EXPIRE
    payload = {"sub": str(user_id), "type": "access", "exp": expire}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(user_id: uuid.UUID, jti: str) -> str:
    """Crea un refresh token JWT de larga duración (default 7 días).

    Incluye JTI (JWT ID) para poder revocarlo individualmente.
    """
    expire = datetime.now(timezone.utc) + REFRESH_TOKEN_EXPIRE
    payload = {"sub": str(user_id), "type": "refresh", "jti": jti, "exp": expire}
    return jwt.encode(payload, settings.JWT_REFRESH_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> uuid.UUID | None:
    """Decodifica y valida un access token."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
        )
        if payload.get("type") != "access":
            return None
        return uuid.UUID(payload["sub"])
    except (PyJWTError, KeyError, ValueError):
        return None


def decode_refresh_token(token: str) -> dict | None:
    """Decodifica y valida un refresh token, devolviendo el payload completo.

    Retorna dict con sub, jti, exp si es válido, None si no.
    """
    try:
        payload = jwt.decode(
            token,
            settings.JWT_REFRESH_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
        )
        if payload.get("type") != "refresh":
            return None
        return payload
    except (PyJWTError, KeyError, ValueError):
        return None