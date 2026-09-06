# Backend — instrucciones para agentes

Proyecto FastAPI (Python 3) con SQLAlchemy 2.0 async + Postgres.
Trabajo e idioma de los mensajes: **español**.

## Comandos

- Activar entorno: `.venv\Scripts\Activate.ps1` (venv del proyecto: `.venv`).
- Correr la suite de tests: `pytest` (desde `backend/`). Requiere **Docker Desktop arriba** (testcontainers levanta un Postgres desechable).
- Subset: `pytest -k "b5 or b6"` o `pytest tests/test_streaming.py`.
- Instalar deps de test: `pip install -r requirements-dev.txt`.
- Antes de terminar una tarea que toca código: correr `pytest` y dejar verde.

## Estructura

- `app/main.py`, `app/config.py`, `app/database.py` — entrypoint, settings, engine async.
- `app/models/` — ORM: `User`, `Conversation`, `Message`.
- `app/auth/` — JWT propio (`jwt_handler.py`), OAuth Google, `get_current_user`.
- `app/ai/` — `base_provider.py` (contrato `agenerate`/`astream`), `groq_provider.py`, `provider_factory.py`.
- `app/core/` — `prompt_controller.py` (pipeline: sanitiza → valida → IA → verifica → guarda), `rate_limiter.py`.
- `app/routers/` — endpoints HTTP.
- `tests/` — suite pytest (B1–B12). Fixtures centrales en `tests/conftest.py`.

## Reglas y gotchas

- **NUNCA tocar** `backend/app/utils/prueba.py` (archivo personal del usuario).
- Los tests **no usan `TestClient` síncrono**: solo `httpx.AsyncClient` +
  `ASGITransport` con `pytest-asyncio` (loop único de sesión, ver `pytest.ini`).
- No golpear la base de desarrollo ni el server que corre con `--reload`
  (venv `.venv`). Los tests usan un contenedor desechable.
- No reemplazar el overlay de `get_db` ni las closures de sesiones de
  `_configure_app`: bajo `ASGITransport` las sesiones de request quedan abiertas
  tras un stream y sus row-locks bloquean el `TRUNCATE`/`DROP` (hang).
- Lectura de invariantes de estado (contadores, iteraciones): siempre con
  **sesión nueva** (`session_factory()`); la sesión fixture `db` tiene el
  `User` cacheado en el identity map (falsos 0).
- Para la IA usar siempre el fixture `fake_provider(FakeProvider(chunks=[...]))`
  o `FakeProvider(fail=True)`; nunca llamar a Groq real en tests.
- Los límites de settings se fijan en `conftest.py` (4/día, 2 por conversación),
  no dependen de `.env`.
- Casos nuevos: `async def test_bNN_descripcion(...)` en `tests/test_<area>.py`,
  consumiendo los fixtures de `conftest.py` (no crear engine/app propios).

Documentación completa de los tests: `documents/TESTING.md`. Lineamientos por fase: `documents/plans/tech-bot-ia-testing-plan.md`.