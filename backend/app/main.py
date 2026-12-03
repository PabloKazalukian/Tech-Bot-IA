import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.core.cleanup_job import cleanup_orphaned_anonymous_users
from app.database import AsyncSessionLocal, engine
from app.logging_middleware import RequestLoggingMiddleware
from app.routers import auth_router, chat_router, conversation_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
logging.getLogger("uvicorn.access").disabled = True
logging.getLogger("httpx").setLevel(logging.WARNING)

# Scheduler global para jobs periódicos
scheduler = AsyncIOScheduler(timezone="UTC")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    # Iniciar job de limpieza cada 24 horas (a medianoche UTC)
    scheduler.add_job(
        _run_cleanup_job,
        "cron",
        hour=0,
        minute=0,
        id="cleanup_orphaned_users",
        replace_existing=True,
    )
    scheduler.start()
    logging.info("Scheduler iniciado: job de limpieza programado a medianoche UTC")
    
    yield
    
    # Shutdown
    scheduler.shutdown(wait=False)
    await engine.dispose()


async def _run_cleanup_job() -> None:
    """Ejecuta el job de limpieza en una sesión propia."""
    async with AsyncSessionLocal() as db:
        try:
            deleted = await cleanup_orphaned_anonymous_users(db, days_old=30)
            logging.info(f"Job limpieza: {deleted} usuarios anónimos huérfanos borrados")
        except Exception as e:
            logging.error(f"Error en job de limpieza: {e}")


app = FastAPI(
    title=settings.APP_NAME,
    docs_url="/docs" if settings.is_dev else None,
    redoc_url="/redoc" if settings.is_dev else None,
    openapi_url="/openapi.json" if settings.is_dev else None,
    lifespan=lifespan,
    proxy_headers=True,
    forwarded_allow_ips="*",
)

# Session middleware para OAuth (Authlib) - usa SESSION_SECRET separado del JWT
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.SESSION_SECRET,
    https_only=settings.cookie_secure_default,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(RequestLoggingMiddleware)

# Versionado /v1
API_V1_PREFIX = "/v1"
app.include_router(auth_router.router, prefix=API_V1_PREFIX)
app.include_router(conversation_router.router, prefix=API_V1_PREFIX)
app.include_router(chat_router.router, prefix=API_V1_PREFIX)


@app.get("/")
async def root():
    base = {"app": settings.APP_NAME, "message": "Backend de EnglishDevBot funcionando"}
    if settings.is_dev:
        base.update({"health": "/health", "docs": "/docs", "redoc": "/redoc"})
    return base


@app.get("/health")
async def health():
    # En prod solo status ok; en dev info adicional
    db_ok = False
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        pass

    if settings.is_dev:
        return {"status": "ok" if db_ok else "degraded", "database": "connected" if db_ok else "disconnected"}
    return {"status": "ok" if db_ok else "degraded"}