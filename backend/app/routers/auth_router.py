import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, oauth2_scheme
from app.auth.google_oauth import oauth
from app.auth.jwt_handler import create_access_token
from app.database import get_db
from app.models.user import User
from app.schemas.schemas import AnonymousSessionResponse, GoogleCallbackResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/anonymous", response_model=AnonymousSessionResponse)
async def create_anonymous_session(
    token: str | None = Depends(oauth2_scheme), db: AsyncSession = Depends(get_db)
):
    """
    Primer contacto del usuario: si ya tiene un token valido, lo devolvemos tal cual
    (idempotente). Si no, generamos un usuario anonimo nuevo con su propio ID.
    """
    if token:
        from app.auth.jwt_handler import decode_access_token

        existing_id = decode_access_token(token)
        if existing_id:
            result = await db.execute(select(User).where(User.id == existing_id))
            if result.scalar_one_or_none():
                return AnonymousSessionResponse(access_token=token, anonymous_id=existing_id)

    new_user = User(anonymous_id=uuid.uuid4(), is_registered=False)
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    access_token = create_access_token(new_user.id)
    return AnonymousSessionResponse(access_token=access_token, anonymous_id=new_user.anonymous_id)


@router.get("/google/login")
async def google_login(request: Request):
    redirect_uri = str(request.url_for("google_callback"))
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/google/callback", name="google_callback", response_model=GoogleCallbackResponse)
async def google_callback(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Vincula la cuenta de Google al usuario anonimo actual (identificado por el JWT
    que ya venia usando), preservando su ID y todo su historial.
    """
    token = await oauth.google.authorize_access_token(request)
    userinfo = token.get("userinfo")
    if not userinfo or not userinfo.get("email"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No se pudo validar con Google")

    google_id = userinfo["sub"]
    email = userinfo["email"]

    # si ese email/google_id ya existia en otro usuario, evitamos duplicar cuentas
    result = await db.execute(select(User).where(User.google_id == google_id))
    existing = result.scalar_one_or_none()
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
    return GoogleCallbackResponse(access_token=access_token, is_registered=True)


@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user
