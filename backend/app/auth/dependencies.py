import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt_handler import decode_access_token
from app.core.ip_hash import hash_ip
from app.database import get_db
from app.models.user import User

# auto_error=False: si no viene token, dejamos pasar (el router de auth decide crear anonimo)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/token", auto_error=False)


async def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Resuelve el usuario autenticado (anonimo o registrado) a partir del JWT.
    Todo usuario -incluso el anonimo- tiene un token valido una vez que
    pega su primera llamada a /auth/anonymous.
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Falta token. Llama primero a /auth/anonymous para obtener uno.",
        )

    user_id = decode_access_token(token)
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido o expirado")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuario no encontrado")

    # actualizar el hash de IP como respaldo de identidad (y persistirlo)
    if request.client:
        user.ip_hash = hash_ip(request.client.host)
        await db.commit()

    return user
