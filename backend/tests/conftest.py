"""Fixtures centrales: contenedor Postgres desechable (testcontainers), app
FastAPI real con las dependencias apuntando al engine de test, y un FakeProvider
para correr sin red a Groq."""

import uuid
from collections.abc import AsyncIterator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import BaseMessage
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from testcontainers.postgres import PostgresContainer

from app.ai.base_provider import AIResponse, BaseAIProvider
from app.auth.dependencies import get_current_user
from app.config import settings
from app.database import Base, get_db
from app.main import app

# Límites deterministas para los tests (independiente de .env)
settings.MAX_MESSAGES_PER_DAY = 4
settings.MAX_MESSAGES_PER_DAY_TRIAL = 2
settings.MAX_ITERATIONS_PER_CONVERSATION = 2

# Cookies sin Secure en los tests (mismo criterio que dev: http localhost/LAN)
settings.ENV = "development"


class FakeProvider(BaseAIProvider):
    """Stub del proveedor: chunks deterministas o fallos controlados."""

    def __init__(
        self,
        chunks: list[str] | None = None,
        fail: bool = False,
        input_tokens: int = 10,
        output_tokens: int = 20,
    ) -> None:
        self._chunks = chunks if chunks is not None else ["Hola", " desde", " el test"]
        self._fail = fail
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens

    async def agenerate(self, messages: list[BaseMessage]) -> AIResponse:
        if self._fail:
            raise RuntimeError("fake provider fallo")
        content = "".join(self._chunks)
        return AIResponse(
            content=content,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
            cost_usd=0.000001,  # costo mínimo para tests
            provider="fake",
            model="test-model",
        )

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[str]:
        if self._fail:
            raise RuntimeError("fake provider fallo")
        for piece in self._chunks:
            yield piece


@pytest_asyncio.fixture(scope="session")
async def postgres_dsn():
    with PostgresContainer("postgres:16-alpine") as postgres:
        url = (
            f"postgresql+asyncpg://{postgres.username}:{postgres.password}"
            f"@{postgres.get_container_host_ip()}:{postgres.get_exposed_port(5432)}/{postgres.dbname}"
        )
        yield url


@pytest_asyncio.fixture(scope="session")
async def engine(postgres_dsn):
    from sqlalchemy.pool import NullPool

    engine = create_async_engine(postgres_dsn, pool_pre_ping=True, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


@pytest_asyncio.fixture(scope="session")
async def session_factory(engine):
    return async_sessionmaker(bind=engine, expire_on_commit=False)


@pytest_asyncio.fixture(scope="function", autouse=True)
async def _configure_app(session_factory):
    """Cada peticion del client usa una session nueva del engine de test.

    Starlette bajo ASGITransport no siempre reanuda el generador de una
    dependencia `yield` tras un StreamingResponse: la session del request
    queda abierta y sus row-locks (FOR UPDATE) bloquean el TRUNCATE/DROP
    posterior. Cerramos aqui TODAS las sessiones creadas durante el test.
    """

    leaked: list = []

    async def _get_db():
        session = session_factory()
        try:
            async with session:
                leaked.append(session)
                yield session
        finally:
            leaked.append(session)

    app.dependency_overrides[get_db] = _get_db
    yield
    app.dependency_overrides.clear()
    for session in leaked:
        await session.close()


@pytest_asyncio.fixture(scope="function", autouse=True)
async def _clean_tables(engine):
    """Cada test arranca con las tablas vacias."""
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text("TRUNCATE users, conversations, messages RESTART IDENTITY CASCADE")
        )
    yield


@pytest_asyncio.fixture(scope="function")
async def db(session_factory) -> AsyncIterator:
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture(scope="function")
async def user(db):
    """Usuario anonimo persistido para los tests (contadores en 0)."""
    from app.models.user import User

    user = User(
        id=uuid.uuid4(),
        anonymous_id=uuid.uuid4(),
        is_registered=False,
        messages_sent_today=0,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@pytest_asyncio.fixture(scope="function")
async def conversation(db, user):
    """Conversacion del usuario de test (topic ingles, 0 iteraciones)."""
    from app.models.conversation import Conversation

    conversation = Conversation(user_id=user.id, title="Conversacion test")
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return conversation


@pytest_asyncio.fixture(scope="function")
def auth_headers(user):
    from app.auth.jwt_handler import create_access_token

    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest_asyncio.fixture(scope="function")
async def client():
    transport = ASGITransport(app=app)
    client = AsyncClient(transport=transport, base_url="http://test")
    try:
        yield client
    finally:
        await client.aclose()


@pytest_asyncio.fixture(scope="function")
def fake_provider(monkeypatch):
    """Inyecta una FakeProvider en los modulos que llaman get_ai_provider."""

    def use(provider: FakeProvider) -> FakeProvider:
        import app.core.prompt_controller as pc
        import app.routers.chat_router as cr

        monkeypatch.setattr(cr, "get_ai_provider", lambda: provider)
        monkeypatch.setattr(pc, "get_ai_provider", lambda: provider)
        return provider

    return use