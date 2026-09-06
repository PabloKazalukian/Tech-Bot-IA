import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.google_oauth import oauth
from app.auth.jwt_handler import create_access_token, decode_access_token
from app.config import settings
from app.core.device_cookie import (
    get_device_id,
    set_device_cookie,
)
from app.database import get_db
from app.models.user import User
from app.schemas.schemas import AnonymousSessionResponse, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

ACCESS_TOKEN_COOKIE = "access_token"


def _set_auth_cookie(response: RedirectResponse | JSONResponse, user_id: uuid.UUID, device_id: uuid.UUID) -> None:
    """Setea la cookie de sesion (JWT httpOnly) y la de dispositivo sobre la respuesta."""
    access_token = create_access_token(user_id)
    response.set_cookie(
        key=ACCESS_TOKEN_COOKIE,
        value=access_token,
        httponly=True,
        secure=True,
        samesite="lax",
    )
    set_device_cookie(response, device_id)


async def _find_anonymous_by_device(db: AsyncSession, device_id: uuid.UUID) -> User | None:
    """Devuelve la cuenta anonima mas reciente del dispositivo, si existe."""
    result = await db.execute(
        select(User)
        .where(User.device_id == device_id)
        .order_by(User.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _resolve_device_id(request: Request) -> uuid.UUID:
    """Device id de la cookie, o uno nuevo si no hay cookie todavia."""
    return get_device_id(request) or uuid.uuid4()


async def _persist_device_id(db: AsyncSession, user: User, device_id: uuid.UUID) -> None:
    """Garantiza que el device_id quede persistido en la fila del usuario."""
    if user.device_id != device_id:
        user.device_id = device_id
        db.add(user)
        await db.commit()
        await db.refresh(user)


@router.post("/anonymous", response_model=AnonymousSessionResponse)
async def create_anonymous_session(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Primer contacto del dispositivo: identifica por la cookie persistente
    `device_id`. Si ya existe una cuenta anonima para ese dispositivo, la reusa;
    si no, crea una nueva y asocia esa cookie. El JWT se entrega como cookie
    httpOnly (no llega al JS ni a la URL).
    """
    device_id = _resolve_device_id(request)
    user = await _find_anonymous_by_device(db, device_id)

    if not user:
        user = User(anonymous_id=uuid.uuid4(), is_registered=False, device_id=device_id)
        db.add(user)
        await db.commit()
        await db.refresh(user)
    else:
        await _persist_device_id(db, user, device_id)

    response = JSONResponse(AnonymousSessionResponse(anonymous_id=user.anonymous_id).model_dump(mode="json"))
    _set_auth_cookie(response, user.id, user.device_id or device_id)
    return response


@router.get("/google/login")
async def google_login(request: Request):
    """
    Inicia el flujo OAuth de Google. El dispositivo ya queda identificado por la
    cookie `device_id` (no hace falta pasar el JWT por query param como antes).
    """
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
    Callback de Google. Resuelve la sesion anonima actual (por cookie), vincula la
    cuenta de Google y, si esa cuenta ya existe en otro usuario, la sesion del
    dispositivo pasa a apuntar a esa cuenta existente (la anonima previa queda
    huerfana; no se borra). Redirige al frontend SIN token en la URL.
    """
    oauth_token = await oauth.google.authorize_access_token(request)
    userinfo = oauth_token.get("userinfo")
    if not userinfo or not userinfo.get("email"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se pudo validar con Google",
        )

    google_id = userinfo["sub"]
    email = userinfo["email"]

    # resolver el dispositivo: la cookie identifica la sesion anonima actual
    device_id = _resolve_device_id(request)

    existing = (
        await db.execute(select(User).where(User.google_id == google_id))
    ).scalar_one_or_none()

    if existing:
        # Escenario A: la cuenta de Google ya existe (vinculada a otro usuario).
        # La sesion de este dispositivo pasa a apuntar a esa cuenta existente.
        await _persist_device_id(db, existing, device_id)
        target_user = existing
    else:
        current_user = await _find_anonymous_by_device(db, device_id) if get_device_id(request) else None
        if current_user:
            # upgrade de la cuenta anonima actual -> cuenta registrada
            current_user.google_id = google_id
            current_user.email = email
            current_user.display_name = userinfo.get("name")
            current_user.is_registered = True
            await _persist_device_id(db, current_user, device_id)
            target_user = current_user
        else:
            # no hay dispositivo ni cuenta registrada: creamos una cuenta registrada nueva
            target_user = User(
                anonymous_id=uuid.uuid4(),
                google_id=google_id,
                email=email,
                display_name=userinfo.get("name"),
                is_registered=True,
                device_id=device_id,
            )
            db.add(target_user)
            await db.commit()
            await db.refresh(target_user)

    response = RedirectResponse(settings.FRONTEND_URL, status_code=status.HTTP_303_SEE_OTHER)
    _set_auth_cookie(response, target_user.id, target_user.device_id or device_id)
    return response


@router.post("/logout")
async def logout(request: Request, db: AsyncSession = Depends(get_db)):
    """
    Cierra la sesion y crea una cuenta ANONIMA NUEVA para este dispositivo.

    Decision de diseno (Fase 1): el logout NO restaura la cuenta anonima previa al
    login. Genera una fila User nueva, aceptando como costo menor que alguien
    pueda resetear su trial deslogueando (evita la complejidad de fusion de cuentas).
    """
    device_id = _resolve_device_id(request)

    new_user = User(anonymous_id=uuid.uuid4(), is_registered=False, device_id=device_id)
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    response = JSONResponse({"anonymous_id": str(new_user.anonymous_id)})
    _set_auth_cookie(response, new_user.id, new_user.device_id or device_id)
    return response


@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user
