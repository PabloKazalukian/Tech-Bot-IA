from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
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


@router.post("/anonymous", response_model=AnonymousSessionResponse)
async def create_anonymous_session(
    request: Request,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Crea o reusa sesión anónima por device_id. Entrega JWT en cookie httpOnly."""
    return await auth_service.create_anonymous_session(request)


@router.get("/google/login")
async def google_login(request: Request, auth_service: AuthService = Depends(get_auth_service)):
    """Inicia flujo OAuth Google. Guarda origen en cookie para redirect correcto."""
    return await auth_service.google_login(request)


@router.get("/google/callback", name="google_callback")
async def google_callback(
    request: Request, auth_service: AuthService = Depends(get_auth_service)
):
    """Callback OAuth Google. Vincula cuenta y redirige al origen original."""
    return await auth_service.google_callback(request)


@router.post("/logout")
async def logout(
    request: Request, auth_service: AuthService = Depends(get_auth_service)
):
    """Cierra sesión y crea nueva cuenta anónima para el dispositivo."""
    return await auth_service.logout(request)


@router.post("/register", response_model=UserOut)
async def register(
    request: Request,
    payload: RegisterRequest,
    auth_service: AuthService = Depends(get_auth_service),
):
    """Registro manual email+password. Upgradea anónima si existe."""
    return await auth_service.register(request, payload)


@router.post("/login", response_model=UserOut)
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