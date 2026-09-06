import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt_handler import decode_access_token
from app.database import get_db
from app.models.user import User

# auto_error=False: si no viene token en el header, dejamos pasar (el auth puede
# venir en la cookie y el router de auth decide crear anonimo)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/token", auto_error=False)

# Precedencia del token: primero la cookie httpOnly (flujo de Fase 1), y como
# respaldo el header Authorization: Bearer (mantiene compatibilidad con los
# tests y clientes no-browser).
def _token_from_request(request: Request, bearer: str | None) -> str | None:
    if bearer:
        return bearer
    return request.cookies.get("access_token")


async def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Resuelve el usuario autenticado (anonimo o registrado) a partir del JWT,
    leido de la cookie httpOnly `access_token` (o del header Authorization como
    respaldo). Todo usuario -incluso el anonimo- tiene un token valido una vez
    que pega su primera llamada a /auth/anonymous.
    """
    resolved_token = _token_from_request(request, token)
    if not resolved_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Falta token. Llama primero a /auth/anonymous para obtener uno.",
        )

    user_id = decode_access_token(resolved_token)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido o expirado")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuario no encontrado")

    # Nota Fase 1: ya no se actualiza el ip_hash en cada request. La identidad
    # se resuelve por la cookie de dispositivo; el ip_hash es solo senal de abuso.

    return user
