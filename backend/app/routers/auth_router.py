from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.core.auth_rate_limiter import auth_rate_limiter
from app.core.csrf import verify_csrf
from app.database import get_db
from app.schemas.schemas import (
    AnonymousSessionResponse,
    LoginRequest,
    RegisterRequest,
    UserOut,
)
from app.services import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


def get_auth_service(db: AsyncSession = Depends(get_db)) -> AuthService:
    return AuthService(db)


def rate_limit_auth(request: Request) -> None:
    """Dependency para rate limiting en endpoints de auth."""
    auth_rate_limiter.check(request)


# CSRF protection para endpoints state-changing
# En desarrollo se saltea (verify_csrf ya maneja esto)
csrf_protect = Depends(verify_csrf)


@router.post("/anonymous", response_model=AnonymousSessionResponse, dependencies=[Depends(rate_limit_auth)])
async def create_anonymous_session(
    request: Request,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Crea o reusa sesión anónima por device_id. Entrega JWT en cookie httpOnly."""
    return await auth_service.create_anonymous_session(request)


@router.get("/google/login", dependencies=[Depends(rate_limit_auth)])
async def google_login(request: Request, auth_service: AuthService = Depends(get_auth_service)):
    """Inicia flujo OAuth Google. Guarda origen en cookie para redirect correcto."""
    return await auth_service.google_login(request)


@router.get("/google/callback", name="google_callback", dependencies=[Depends(rate_limit_auth)])
async def google_callback(
    request: Request, auth_service: AuthService = Depends(get_auth_service)
):
    """Callback OAuth Google. Vincula cuenta y redirige al origen original."""
    return await auth_service.google_callback(request)


@router.post("/logout", dependencies=[Depends(rate_limit_auth), csrf_protect])
async def logout(
    request: Request, auth_service: AuthService = Depends(get_auth_service)
):
    """Cierra sesión y crea nueva cuenta anónima para el dispositivo."""
    return await auth_service.logout(request)


@router.post("/register", response_model=UserOut, dependencies=[Depends(rate_limit_auth), csrf_protect])
async def register(
    request: Request,
    payload: RegisterRequest,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Registro manual email+password. Upgradea anónima si existe."""
    return await auth_service.register(request, payload)


@router.post("/login", response_model=UserOut, dependencies=[Depends(rate_limit_auth), csrf_protect])
async def login(
    request: Request,
    payload: LoginRequest,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Login email+password. Verifica credenciales y entrega JWT en cookie."""
    return await auth_service.login(request, payload)


@router.get("/me", response_model=UserOut)
async def get_me(current_user=Depends(get_current_user)):
    return current_user


@router.post("/refresh", dependencies=[Depends(rate_limit_auth), csrf_protect])
async def refresh_tokens(
    request: Request,
    response: Response,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Rota refresh token: valida el actual, lo revoca y emite nuevos access+refresh."""
    return await auth_service.refresh_tokens(request, response)