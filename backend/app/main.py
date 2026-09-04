from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.routers import auth_router, chat_router, conversation_router

app = FastAPI(title=settings.APP_NAME)

# necesario para el flujo de OAuth (Authlib guarda el "state" en la sesion)
app.add_middleware(SessionMiddleware, secret_key=settings.JWT_SECRET)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # restringir en produccion al dominio del frontend
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router)
app.include_router(conversation_router.router)
app.include_router(chat_router.router)


@app.get("/health")
async def health():
    return {"status": "ok", "ai_provider": settings.AI_PROVIDER}
