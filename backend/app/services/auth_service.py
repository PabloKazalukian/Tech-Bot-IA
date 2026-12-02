import uuid
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.google_oauth import oauth
from app.auth.jwt_handler import create_access_token, decode_access_token
from app.auth.password import hash_password, verify_password
from app.config import settings
from app.core.cookies import (
    cookie_secure_for_origin,
    get_request_origin,
    is_allowed_frontend_origin,
)
from app.core.device_cookie import get_device_id, set_device_cookie
from app.models.user import User
from app.schemas.schemas import LoginRequest, RegisterRequest
from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse


ACCESS_TOKEN_COOKIE = "access_token"
AUTH_ORIGIN_COOKIE = "auth_origin"


class AuthService:
    """Capa de servicio para lógica de autenticación.
    
    Encapsula: registro, login, logout, OAuth Google, upgrade anónimo→registrado.
    Los routers solo manejan HTTP/cookies; la lógica de negocio vive aquí.
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    # ------------------------------------------------------------------ #
    # Helpers internos
    # ------------------------------------------------------------------ #
    async def _find_anonymous_by_device(self, device_id: uuid.UUID) -> User | None:
        """Encuentra usuario anónimo activo (no borrado) por device_id."""
        result = await self.db.execute(
            select(User)
            .where(
                User.device_id == device_id,
                User.deleted_at.is_(None),  # solo usuarios activos
            )
            .order_by(User.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    def _resolve_device_id(self, request: Request) -> uuid.UUID:
        return get_device_id(request) or uuid.uuid4()

    async def _persist_device_id(self, user: User, device_id: uuid.UUID) -> None:
        if user.device_id != device_id:
            user.device_id = device_id
            self.db.add(user)
            await self.db.commit()
            await self.db.refresh(user)

    async def _commit_user(self, user: User, device_id: uuid.UUID) -> User:
        if user.device_id != device_id:
            user.device_id = device_id
        self.db.add(user)
        await self.db.commit()
        await self.db.refresh(user)
        return user

    def _set_auth_cookie(
        self,
        response: RedirectResponse | JSONResponse,
        user_id: uuid.UUID,
        device_id: uuid.UUID,
        secure: bool | None = None,
    ) -> None:
        secure_flag = cookie_secure_for_origin(None) if secure is None else secure
        access_token = create_access_token(user_id)
        response.set_cookie(
            key=ACCESS_TOKEN_COOKIE,
            value=access_token,
            httponly=True,
            secure=secure_flag,
            samesite="lax",
        )
        set_device_cookie(response, device_id, secure=secure_flag)

    # ------------------------------------------------------------------ #
    # API pública
    # ------------------------------------------------------------------ #
    async def create_anonymous_session(self, request: Request) -> JSONResponse:
        device_id = self._resolve_device_id(request)
        user = await self._find_anonymous_by_device(device_id)

        if not user:
            user = User(anonymous_id=uuid.uuid4(), is_registered=False, device_id=device_id)
            self.db.add(user)
            await self.db.commit()
            await self.db.refresh(user)
        else:
            await self._persist_device_id(user, device_id)

        response = JSONResponse({"anonymous_id": str(user.anonymous_id)})
        self._set_auth_cookie(
            response,
            user.id,
            user.device_id or device_id,
            secure=cookie_secure_for_origin(get_request_origin(request)),
        )
        return response

    async def google_login(self, request: Request):
        if not settings.GOOGLE_CLIENT_ID:
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail="Google OAuth no está configurado (falta GOOGLE_CLIENT_ID).",
            )

        origin = get_request_origin(request) or settings.FRONTEND_URL
        if not is_allowed_frontend_origin(origin):
            origin = settings.FRONTEND_URL

        redirect_uri = str(request.url_for("google_callback"))
        response = await oauth.google.authorize_redirect(request, redirect_uri)
        response.set_cookie(
            key=AUTH_ORIGIN_COOKIE,
            value=origin,
            httponly=True,
            secure=cookie_secure_for_origin(origin),
            samesite="lax",
            max_age=600,
        )
        return response

    async def google_callback(self, request: Request) -> RedirectResponse:
        origin = request.cookies.get(AUTH_ORIGIN_COOKIE)
        if not is_allowed_frontend_origin(origin):
            origin = settings.FRONTEND_URL

        oauth_token = await oauth.google.authorize_access_token(request)
        userinfo = oauth_token.get("userinfo")
        if not userinfo or not userinfo.get("email"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se pudo validar con Google",
            )

        google_id = userinfo["sub"]
        email = userinfo["email"]
        device_id = self._resolve_device_id(request)

        existing = (
            await self.db.execute(
                select(User).where(
                    User.google_id == google_id,
                    User.deleted_at.is_(None),  # solo usuarios activos
                )
            )
        ).scalar_one_or_none()

        if existing:
            await self._persist_device_id(existing, device_id)
            target_user = existing
        else:
            current_user = (
                await self._find_anonymous_by_device(device_id)
                if get_device_id(request)
                else None
            )
            # Si hay usuario anónimo actual, lo marcamos como borrado (soft delete)
            # y creamos uno NUEVO registrado (para mantener auditoría y no cambiar user_id
            # de un usuario ya borrado)
            if current_user:
                current_user.deleted_at = datetime.now(timezone.utc)
                self.db.add(current_user)
                await self.db.commit()
            
            # Crear nuevo usuario registrado (sea que hubo current_user o no)
            target_user = User(
                anonymous_id=uuid.uuid4(),
                google_id=google_id,
                email=email,
                display_name=userinfo.get("name"),
                is_registered=True,
                device_id=device_id,
            )
            self.db.add(target_user)
            await self.db.commit()
            await self.db.refresh(target_user)

        response = RedirectResponse(
            origin or settings.FRONTEND_URL, status_code=status.HTTP_303_SEE_OTHER
        )
        response.delete_cookie(
            AUTH_ORIGIN_COOKIE,
            path="/",
            httponly=True,
            secure=cookie_secure_for_origin(origin),
            samesite="lax",
        )
        self._set_auth_cookie(
            response,
            target_user.id,
            target_user.device_id or device_id,
            secure=cookie_secure_for_origin(origin),
        )
        return response

    async def logout(self, request: Request) -> JSONResponse:
        device_id = self._resolve_device_id(request)

        # 1. Intentar obtener usuario actual del JWT en cookie para soft-delete
        access_token = request.cookies.get(ACCESS_TOKEN_COOKIE)
        if access_token:
            user_id = decode_access_token(access_token)
            if user_id:
                result = await self.db.execute(
                    select(User).where(
                        User.id == user_id,
                        User.deleted_at.is_(None),
                    )
                )
                current_user = result.scalar_one_or_none()
                if current_user:
                    # Soft delete: marcar como borrado lógicamente
                    current_user.deleted_at = datetime.now(timezone.utc)
                    self.db.add(current_user)
                    await self.db.commit()

        # 2. Crear nueva sesión anónima para el dispositivo
        new_user = User(anonymous_id=uuid.uuid4(), is_registered=False, device_id=device_id)
        self.db.add(new_user)
        await self.db.commit()
        await self.db.refresh(new_user)

        response = JSONResponse({"anonymous_id": str(new_user.anonymous_id)})
        self._set_auth_cookie(
            response,
            new_user.id,
            new_user.device_id or device_id,
            secure=cookie_secure_for_origin(get_request_origin(request)),
        )
        return response

    async def register(self, request: Request, payload: RegisterRequest) -> JSONResponse:
        device_id = self._resolve_device_id(request)
        email = payload.email.strip().lower()

        existing = await self.db.execute(
            select(User).where(
                User.email == email,
                User.deleted_at.is_(None),  # solo usuarios activos
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ya existe una cuenta con ese correo.",
            )

        hashed = hash_password(payload.password)

        current_user = (
            await self._find_anonymous_by_device(device_id)
            if get_device_id(request)
            else None
        )

        if current_user:
            # Soft delete del usuario anónimo anterior
            current_user.deleted_at = datetime.now(timezone.utc)
            self.db.add(current_user)
            await self.db.commit()
        
        # Crear nuevo usuario registrado (sea que hubo current_user o no)
        target_user = User(
            anonymous_id=uuid.uuid4(),
            email=email,
            password_hash=hashed,
            display_name=payload.display_name or email.split("@")[0],
            is_registered=True,
            device_id=device_id,
        )
        self.db.add(target_user)
        await self.db.commit()
        await self.db.refresh(target_user)

        response = JSONResponse(
            {
                "id": str(target_user.id),
                "anonymous_id": str(target_user.anonymous_id),
                "email": target_user.email,
                "display_name": target_user.display_name,
                "is_registered": target_user.is_registered,
                "messages_sent_today": target_user.messages_sent_today,
                "messages_remaining_today": target_user.daily_message_limit
                - target_user.messages_sent_today,
                "daily_message_limit": target_user.daily_message_limit,
            }
        )
        self._set_auth_cookie(
            response,
            target_user.id,
            target_user.device_id or device_id,
            secure=cookie_secure_for_origin(get_request_origin(request)),
        )
        return response

    async def login(self, request: Request, payload: LoginRequest) -> JSONResponse:
        email = payload.email.strip().lower()

        result = await self.db.execute(
            select(User).where(
                User.email == email,
                User.deleted_at.is_(None),  # solo usuarios activos
            )
        )
        user = result.scalar_one_or_none()

        if not user or not user.password_hash or not verify_password(
            payload.password, user.password_hash
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Correo o contraseña incorrectos.",
            )

        device_id = self._resolve_device_id(request)
        user = await self._commit_user(user, device_id)

        response = JSONResponse(
            {
                "id": str(user.id),
                "anonymous_id": str(user.anonymous_id),
                "email": user.email,
                "display_name": user.display_name,
                "is_registered": user.is_registered,
                "messages_sent_today": user.messages_sent_today,
                "messages_remaining_today": user.daily_message_limit
                - user.messages_sent_today,
                "daily_message_limit": user.daily_message_limit,
            }
        )
        self._set_auth_cookie(
            response,
            user.id,
            user.device_id or device_id,
            secure=cookie_secure_for_origin(get_request_origin(request)),
        )
        return response