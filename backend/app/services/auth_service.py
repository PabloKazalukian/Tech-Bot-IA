import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.google_oauth import oauth
from app.auth.jwt_handler import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
)
from app.auth.password import hash_password, verify_password
from app.config import settings
from app.core.cookies import (
    get_cookie_settings,
    get_request_origin,
    is_allowed_frontend_origin,
)
from app.core.csrf import set_csrf_cookie, get_csrf_token_for_frontend
from app.core.device_cookie import get_client_ip, get_device_id, set_device_cookie
from app.core.ip_hash import hash_ip
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.schemas import LoginRequest, RegisterRequest
from fastapi import HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse


ACCESS_TOKEN_COOKIE = "access_token"
REFRESH_TOKEN_COOKIE = "refresh_token"
AUTH_ORIGIN_COOKIE = "auth_origin"


class AuthService:
    """Capa de servicio para lógica de autenticación.

    Encapsula: registro, login, logout, OAuth Google, upgrade anónimo→registrado,
    refresh tokens con rotación y revocación.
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

    async def _set_auth_cookies(
        self,
        response: Response,
        user_id: uuid.UUID,
        device_id: uuid.UUID,
        request: Request | None = None,
    ) -> None:
        """Setea access token + refresh token + CSRF en cookies httpOnly.

        Usa get_cookie_settings para Secure/SameSite automáticos según entorno y cross-site.
        """
        if not request:
            raise ValueError("Request requerido para determinar configuración de cookies")

        cookie_settings = get_cookie_settings(request)

        # Access token (corta duración: 15 min)
        access_token = create_access_token(user_id)
        response.set_cookie(
            key=ACCESS_TOKEN_COOKIE,
            value=access_token,
            max_age=settings.JWT_ACCESS_EXPIRE_MINUTES * 60,
            **cookie_settings,
        )

        # Refresh token (larga duración: 7 días) - se guarda en BD con JTI
        jti = uuid.uuid4().hex
        refresh_token = create_refresh_token(user_id, jti)

        # Persistir refresh token en BD
        rt = RefreshToken(
            jti=jti,
            user_id=user_id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.JWT_REFRESH_EXPIRE_DAYS),
            user_agent=request.headers.get("user-agent"),
            ip_hash=None,
        )
        client_ip = get_client_ip(request)
        rt.ip_hash = hash_ip(client_ip) if client_ip else None

        self.db.add(rt)
        await self.db.commit()
        await self.db.refresh(rt)

        response.set_cookie(
            key=REFRESH_TOKEN_COOKIE,
            value=refresh_token,
            max_age=settings.JWT_REFRESH_EXPIRE_DAYS * 24 * 60 * 60,
            **cookie_settings,
        )

        # Device cookie
        set_device_cookie(response, device_id, request)

        # CSRF token (double-submit cookie pattern)
        set_csrf_cookie(response, request)

    async def _create_refresh_token(
        self, user_id: uuid.UUID, request: Request | None = None
    ) -> tuple[str, RefreshToken]:
        """Crea y persiste un nuevo refresh token, retorna (token, RefreshToken)."""
        jti = uuid.uuid4().hex
        token = create_refresh_token(user_id, jti)

        rt = RefreshToken(
            jti=jti,
            user_id=user_id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.JWT_REFRESH_EXPIRE_DAYS),
            user_agent=request.headers.get("user-agent") if request else None,
            ip_hash=None,
        )
        if request:
            client_ip = get_client_ip(request)
            rt.ip_hash = hash_ip(client_ip) if client_ip else None

        self.db.add(rt)
        await self.db.commit()
        await self.db.refresh(rt)
        return token, rt

    async def _revoke_refresh_token(self, jti: str) -> bool:
        """Revoca un refresh token por su JTI. Retorna True si existía y fue revocado."""
        result = await self.db.execute(
            select(RefreshToken).where(RefreshToken.jti == jti)
        )
        rt = result.scalar_one_or_none()
        if rt and not rt.is_revoked:
            rt.revoked_at = datetime.now(timezone.utc)
            self.db.add(rt)
            await self.db.commit()
            return True
        return False

    async def _revoke_all_user_refresh_tokens(self, user_id: uuid.UUID) -> int:
        """Revoca todos los refresh tokens activos de un usuario. Retorna cantidad revocados."""
        result = await self.db.execute(
            select(RefreshToken).where(
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
            )
        )
        tokens = result.scalars().all()
        count = 0
        for rt in tokens:
            rt.revoked_at = datetime.now(timezone.utc)
            self.db.add(rt)
            count += 1
        if count:
            await self.db.commit()
        return count

    async def _rotate_refresh_token(self, old_jti: str, user_id: uuid.UUID, request: Request) -> str | None:
        """Rota un refresh token: revoca el antiguo y crea uno nuevo.

        Retorna el nuevo refresh token o None si el antiguo no era válido.
        """
        # Verificar que el token antiguo existe, pertenece al usuario y no está revocado
        result = await self.db.execute(
            select(RefreshToken).where(
                RefreshToken.jti == old_jti,
                RefreshToken.user_id == user_id,
            )
        )
        old_rt = result.scalar_one_or_none()

        if not old_rt or old_rt.is_revoked or old_rt.is_expired:
            return None

        # Revocar el antiguo
        old_rt.revoked_at = datetime.now(timezone.utc)
        self.db.add(old_rt)

        # Crear uno nuevo
        new_token, _ = await self._create_refresh_token(user_id, request)
        await self.db.commit()
        return new_token

    def _clear_auth_cookies(self, response: Response, request: Request) -> None:
        """Limpia las cookies de auth (access + refresh)."""
        cookie_settings = get_cookie_settings(request)
        response.delete_cookie(ACCESS_TOKEN_COOKIE, **cookie_settings)
        response.delete_cookie(REFRESH_TOKEN_COOKIE, **cookie_settings)

    # ------------------------------------------------------------------ #
    # API pública
    # ------------------------------------------------------------------ #
    async def create_anonymous_session(self, request: Request) -> JSONResponse:
        device_id = self._resolve_device_id(request)
        user = await self._find_anonymous_by_device(device_id)

        # Obtener y hashear IP del cliente para rate limiting / detección de abuso
        client_ip = get_client_ip(request)
        ip_hash = hash_ip(client_ip) if client_ip else None

        if not user:
            user = User(
                anonymous_id=uuid.uuid4(),
                is_registered=False,
                device_id=device_id,
                ip_hash=ip_hash,
            )
            self.db.add(user)
            await self.db.commit()
            await self.db.refresh(user)
        else:
            await self._persist_device_id(user, device_id)
            # Actualizar ip_hash si cambió
            if ip_hash and user.ip_hash != ip_hash:
                user.ip_hash = ip_hash
                self.db.add(user)
                await self.db.commit()
                await self.db.refresh(user)

        response = JSONResponse({"anonymous_id": str(user.anonymous_id)})
        await self._set_auth_cookies(response, user.id, user.device_id or device_id, request=request)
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

        # Verificar que el email esté verificado por Google
        if not userinfo.get("email_verified"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El correo de Google no está verificado",
            )

        google_id = userinfo["sub"]
        email = userinfo["email"].lower().strip()
        device_id = self._resolve_device_id(request)

        # Obtener y hashear IP del cliente
        client_ip = get_client_ip(request)
        ip_hash = hash_ip(client_ip) if client_ip else None

        # 1. Buscar si ya existe usuario con este google_id
        existing_by_google = (
            await self.db.execute(
                select(User).where(
                    User.google_id == google_id,
                    User.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()

        if existing_by_google:
            await self._persist_device_id(existing_by_google, device_id)
            if ip_hash and existing_by_google.ip_hash != ip_hash:
                existing_by_google.ip_hash = ip_hash
                self.db.add(existing_by_google)
                await self.db.commit()
                await self.db.refresh(existing_by_google)
            target_user = existing_by_google
        else:
            # 2. Buscar si ya existe un usuario REGISTRADO con este email (ej. registro con password)
            existing_by_email = (
                await self.db.execute(
                    select(User).where(
                        User.email == email,
                        User.is_registered == True,
                        User.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()

            if existing_by_email:
                # Vincular cuenta Google al usuario existente registrado
                existing_by_email.google_id = google_id
                existing_by_email.display_name = existing_by_email.display_name or userinfo.get("name")
                await self._persist_device_id(existing_by_email, device_id)
                if ip_hash and existing_by_email.ip_hash != ip_hash:
                    existing_by_email.ip_hash = ip_hash
                self.db.add(existing_by_email)
                await self.db.commit()
                await self.db.refresh(existing_by_email)
                target_user = existing_by_email
            else:
                # 3. Buscar sesión anónima del dispositivo actual para upgrade
                current_user = (
                    await self._find_anonymous_by_device(device_id)
                    if get_device_id(request)
                    else None
                )
                if current_user:
                    # Upgrade in-place: vincular cuenta Google a la sesión anónima existente
                    current_user.google_id = google_id
                    current_user.email = email
                    current_user.display_name = current_user.display_name or userinfo.get("name")
                    current_user.is_registered = True
                    current_user.ip_hash = ip_hash or current_user.ip_hash
                    target_user = current_user
                else:
                    # 4. Crear nuevo usuario registrado (no había sesión anónima previa)
                    target_user = User(
                        anonymous_id=uuid.uuid4(),
                        google_id=google_id,
                        email=email,
                        display_name=userinfo.get("name"),
                        is_registered=True,
                        device_id=device_id,
                        ip_hash=ip_hash,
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
        await self._set_auth_cookies(response, target_user.id, target_user.device_id or device_id, request=request)
        return response

    async def logout(self, request: Request) -> JSONResponse:
        device_id = self._resolve_device_id(request)

        # 1. Revocar refresh tokens del usuario actual (si está logueado)
        access_token = request.cookies.get(ACCESS_TOKEN_COOKIE)
        if access_token:
            user_id = decode_access_token(access_token)
            if user_id:
                # Revocar todos los refresh tokens de este usuario
                await self._revoke_all_user_refresh_tokens(user_id)

                # Soft-delete SOLO si es usuario ANÓNIMO (trial).
                # Los usuarios REGISTERED se mantienen activos para poder hacer login de nuevo.
                result = await self.db.execute(
                    select(User).where(
                        User.id == user_id,
                        User.deleted_at.is_(None),
                        User.is_registered == False,
                    )
                )
                current_user = result.scalar_one_or_none()
                if current_user:
                    current_user.deleted_at = datetime.now(timezone.utc)
                    self.db.add(current_user)
                    await self.db.commit()

        # Obtener y hashear IP del cliente para la nueva sesión anónima
        client_ip = get_client_ip(request)
        ip_hash = hash_ip(client_ip) if client_ip else None

        # 2. Crear nueva sesión anónima para el dispositivo
        new_user = User(
            anonymous_id=uuid.uuid4(),
            is_registered=False,
            device_id=device_id,
            ip_hash=ip_hash,
        )
        self.db.add(new_user)
        await self.db.commit()
        await self.db.refresh(new_user)

        response = JSONResponse({"anonymous_id": str(new_user.anonymous_id)})
        self._clear_auth_cookies(response, request)
        await self._set_auth_cookies(response, new_user.id, new_user.device_id or device_id, request=request)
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

        hashed = await hash_password(payload.password)

        current_user = (
            await self._find_anonymous_by_device(device_id)
            if get_device_id(request)
            else None
        )

        # Obtener y hashear IP del cliente
        client_ip = get_client_ip(request)
        ip_hash = hash_ip(client_ip) if client_ip else None

        if current_user:
            # Upgrade in-place: marcar como registrado y agregar credenciales
            current_user.email = email
            current_user.password_hash = hashed
            current_user.display_name = payload.display_name or email.split("@")[0]
            current_user.is_registered = True
            current_user.ip_hash = ip_hash or current_user.ip_hash
            target_user = current_user
        else:
            # Crear nuevo usuario registrado (no había sesión anónima previa)
            target_user = User(
                anonymous_id=uuid.uuid4(),
                email=email,
                password_hash=hashed,
                display_name=payload.display_name or email.split("@")[0],
                is_registered=True,
                device_id=device_id,
                ip_hash=ip_hash,
            )
            self.db.add(target_user)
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
        await self._set_auth_cookies(response, target_user.id, target_user.device_id or device_id, request=request)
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

        # Timing attack protection: siempre ejecutar verify_password
        # Usar hash dummy si no existe usuario o no tiene password_hash
        dummy_hash = "$2b$12$dummyhashdummyhashdummyhashdummyhashdummy"
        hash_to_check = user.password_hash if user and user.password_hash else dummy_hash

        valid = await verify_password(payload.password, hash_to_check)

        if not user or not user.password_hash or not valid:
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
        await self._set_auth_cookies(response, user.id, user.device_id or device_id, request=request)
        return response

    async def refresh_tokens(self, request: Request, response: Response) -> JSONResponse:
        """Rota refresh token: valida el actual, lo revoca y emite nuevos access+refresh."""
        refresh_token = request.cookies.get(REFRESH_TOKEN_COOKIE)
        if not refresh_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token requerido",
            )

        # Decodificar y validar refresh token
        payload = decode_refresh_token(refresh_token)
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token inválido o expirado",
            )

        user_id = uuid.UUID(payload["sub"])
        jti = payload["jti"]

        # Rotar: revoca el antiguo y crea uno nuevo
        new_refresh_token = await self._rotate_refresh_token(jti, user_id, request)
        if not new_refresh_token:
            # Token inválido, revocado o expirado -> revocar todos por seguridad
            await self._revoke_all_user_refresh_tokens(user_id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token inválido, sesión terminada",
            )

        # Generar nuevo access token
        access_token = create_access_token(user_id)

        # Obtener usuario para device_id
        result = await self.db.execute(
            select(User).where(User.id == user_id, User.deleted_at.is_(None))
        )
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Usuario no encontrado",
            )

        # Setear nuevas cookies usando get_cookie_settings
        cookie_settings = get_cookie_settings(request)
        response.set_cookie(
            key=ACCESS_TOKEN_COOKIE,
            value=access_token,
            max_age=settings.JWT_ACCESS_EXPIRE_MINUTES * 60,
            **cookie_settings,
        )
        response.set_cookie(
            key=REFRESH_TOKEN_COOKIE,
            value=new_refresh_token,
            max_age=settings.JWT_REFRESH_EXPIRE_DAYS * 24 * 60 * 60,
            **cookie_settings,
        )

        # Rotar CSRF token
        from app.core.csrf import set_csrf_cookie
        set_csrf_cookie(response, request)

        return JSONResponse({"status": "tokens refreshed"})

    async def get_current_user(self, request: Request) -> User | None:
        """Obtiene el usuario actual desde el access token en cookie."""
        access_token = request.cookies.get(ACCESS_TOKEN_COOKIE)
        if not access_token:
            return None
        user_id = decode_access_token(access_token)
        if not user_id:
            return None
        result = await self.db.execute(
            select(User).where(
                User.id == user_id,
                User.deleted_at.is_(None),
            )
        )
        return result.scalar_one_or_none()