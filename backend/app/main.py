import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.logging_middleware import RequestLoggingMiddleware
from app.routers import auth_router, chat_router, conversation_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    datefmt="%H:%M:%S",
)
# el middleware de requests ya loguea cada llamada; apagamos el access log de uvicorn
logging.getLogger("uvicorn.access").disabled = True
# el cliente HTTP interno (httpx) loguea cada llamada a Groq/OAuth en INFO; silencioso
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title=settings.APP_NAME)

# necesario para el flujo de OAuth (Authlib guarda el "state" en la sesion)
# https_only=False en dev (http localhost/LAN), True en prod (https)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.JWT_SECRET,
    https_only=settings.cookie_secure_default,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# log estilo Nest para cada request (metodo, ruta, status, duracion, ip, user)
app.add_middleware(RequestLoggingMiddleware)

app.include_router(auth_router.router)
app.include_router(conversation_router.router)
app.include_router(chat_router.router)


@app.get("/")
async def root():
    return {
        "app": settings.APP_NAME,
        "message": "Backend de EnglishDevBot funcionando",
        "health": "/health",
        "docs": "/docs",
        "redoc": "/redoc",
    }


@app.get("/health")
async def health():
    return {"status": "ok", "ai_provider": settings.AI_PROVIDER}
