import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, oauth2_scheme
from app.auth.google_oauth import oauth
from app.auth.jwt_handler import create_access_token, decode_access_token
from app.config import settings
from app.core.ip_hash import hash_ip
from app.database import get_db
from app.models.user import User
from app.schemas.schemas import AnonymousSessionResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/anonymous", response_model=AnonymousSessionResponse)
async def create_anonymous_session(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
):
    """
    Primer contacto del usuario: si ya tiene un token valido, lo devolvemos tal cual
    (idempotente). Si no hay token valido, recuperamos por hash de IP el usuario
    anonimo mas reciente de esa IP antes de crear uno nuevo.
    """
    client_ip = request.client.host if request.client else ""
    ip_hash = hash_ip(client_ip)

    if token:
        existing_id = decode_access_token(token)
        if existing_id:
            result = await db.execute(select(User).where(User.id == existing_id))
            user = result.scalar_one_or_none()
            if user:
                user.ip_hash = ip_hash
                await db.commit()
                return AnonymousSessionResponse(
                    access_token=token, anonymous_id=user.anonymous_id
                )

    result = await db.execute(
        select(User)
        .where(User.ip_hash == ip_hash)
        .order_by(User.created_at.desc())
        .limit(1)
    )
    user = result.scalar_one_or_none()

    if user:
        user.ip_hash = ip_hash
        db.add(user)
        await db.commit()
        await db.refresh(user)

        access_token = create_access_token(user.id)
        return AnonymousSessionResponse(
            access_token=access_token, anonymous_id=user.anonymous_id
        )

    new_user = User(anonymous_id=uuid.uuid4(), is_registered=False, ip_hash=ip_hash)
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    access_token = create_access_token(new_user.id)
    return AnonymousSessionResponse(
        access_token=access_token, anonymous_id=new_user.anonymous_id
    )


@router.get("/google/login")
async def google_login(request: Request, token: str | None = None):
    """
    Recibe el JWT anonimo actual por query param (el browser no puede mandar
    Authorization header en un redirect) y lo guarda en la sesion para que el
    callback lo recupere y vincule la MISMA cuenta.
    """
    if token:
        request.session["anonymous_token"] = token

    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Google OAuth no esta configurado (falta GOOGLE_CLIENT_ID).",
        )

    redirect_uri = str(request.url_for("google_callback"))
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/google/callback", name="google_callback")
async def google_callback(request: Request, db: AsyncSession = Depends(get_db)):
    """
    Recupera el token anonimo de la sesion (guardado por /google/login?token=...),
    vincula la cuenta de Google a ese usuario y redirige al frontend con el
    access_token nuevo.
    """
    anon_token = request.session.pop("anonymous_token", None)
    if not anon_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Falta token anonimo. Usa /auth/google/login?token=<jwt> para iniciar el flujo.",
        )

    user_id = decode_access_token(anon_token)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Token invalido o expirado"
        )

    result = await db.execute(select(User).where(User.id == user_id))
    current_user = result.scalar_one_or_none()
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuario no encontrado"
        )

    oauth_token = await oauth.google.authorize_access_token(request)
    userinfo = oauth_token.get("userinfo")
    if not userinfo or not userinfo.get("email"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se pudo validar con Google",
        )

    google_id = userinfo["sub"]
    email = userinfo["email"]

    existing = (
        await db.execute(select(User).where(User.google_id == google_id))
    ).scalar_one_or_none()
    if existing and existing.id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Esa cuenta de Google ya esta vinculada a otro usuario.",
        )

    current_user.google_id = google_id
    current_user.email = email
    current_user.display_name = userinfo.get("name")
    current_user.is_registered = True
    db.add(current_user)
    await db.commit()

    access_token = create_access_token(current_user.id)
    redirect_url = f"{settings.FRONTEND_URL}/?access_token={access_token}"
    return RedirectResponse(redirect_url)


@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user