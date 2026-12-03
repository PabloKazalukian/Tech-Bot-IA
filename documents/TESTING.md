# Tech-Bot-IA — Cómo funcionan los tests

> Estado 2026-12-03: **backend `pytest`: 78 passed** (B1–B12 + B9/B10 de resiliencia/streaming + observabilidad + auth manual/device/cookies + guardrails + fallback + **auth E2E** + migraciones) · **frontend `vitest`: 21 passed** · `tsc --noEmit` limpio.

El repo tiene dos suites independientes que verifican los invariantes que se
validaron a mano al integrar conversaciones + chat. Ambos corren **offline**:

- **Backend** (FastAPI/SQLAlchemy async/Postgres): `pytest` in-process sobre un
  contenedor **Postgres desechable** y un **proveedor de IA fake** (sin red a Groq).
- **Frontend** (Next 16/React 19): `vitest` en **jsdom** con **Testing Library**,
  mockeando `fetch` y los módulos de contexto/API (sin HTTP real).

Ningún test toca la base de desarrollo, los datos del usuario dev ni el server
en ejecución.

---

## 1. Backend (`backend/`)

### Cómo correr

```sh
# 1. Docker Desktop debe estar arriba (testcontainers levanta Postgres)
cd backend

# 2. Entorno (una vez)
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# 3. Correr la suite (o un subset)
pytest                              # los 78
pytest -k b1                        # solo los de "b1"
pytest -k "b5 or b6"                # streaming
pytest tests/test_streaming.py      # un archivo
pytest tests/test_observability.py  # health/ready/metrics/logs
pytest tests/test_fallback_provider.py  # circuit breaker / resiliencia IA
```

### Arquitectura del fixture

Todo el `setup` vive en `backend/tests/conftest.py`, armado como una cadena de
fixtures async (session/testcontainers → engine → session factory → app).

| Fixture | Scope | Qué hace |
| --- | --- | --- |
| `postgres_dsn` | session | Levanta `postgres:16-alpine` (testcontainers, puerto aleatorio, auto-limpieza vía Ryuk) y expone la DSN async. |
| `engine` | session | `create_async_engine(..., poolclass=NullPool)` + `Base.metadata.create_all` (+ `drop_all` al final) → esquema limpio por corrida. |
| `session_factory` | session | `async_sessionmaker(bind=engine, expire_on_commit=False)` para abrir sesiones nuevas bajo demanda. |
| `_configure_app` (autouse) | function | `app.dependency_overrides[get_db]` → cada petición usa una sesión nueva del engine de test; además **trackea y cierra todas las sesiones** al terminar el test (detalle crítico, ver gotchas). |
| `_clean_tables` (autouse) | function | `TRUNCATE users, conversations, messages RESTART IDENTITY CASCADE` → cada test arranca con tablas vacías. |
| `db` | function | Una sesión SQLAlchemy para asserts directos. |
| `user` | function | `User` anónimo persistido (`messages_sent_today=0`). |
| `conversation` | function | Conversación del usuario de test. |
| `auth_headers` | function | Header `Authorization: Bearer <jwt>` generado con el JWT handler real. |
| `client` | function | `httpx.AsyncClient(ASGITransport(app))` — ejecuta la **app real** in-process, sin socket. |
| `fake_provider` | function | `monkeypatch` a `get_ai_provider` en `chat_router` y `prompt_controller`; devuelve `use(provider)` para inyectar el `FakeProvider` de cada caso. |

`FakeProvider` (`conftest.py`) es un stub de `BaseAIProvider` con chunks
deterministas (`["Hola", " desde", " el test"]`). Para simular fallos acepta:

- `fail=True` → `RuntimeError` genérico (legacy).
- `fail_status=<int>` → `httpx.HTTPStatusError` con ese status (p. ej. `400`,
  `429`, `500`), para testear el cooldown selectivo del circuit breaker.
- `fail_exception=<Exception>` → la excepción exacta (p. ej.
  `asyncio.TimeoutError`).

### Configuración (`pytest.ini`)

```ini
asyncio_mode = auto                          # los test_* async se corren solos
asyncio_default_fixture_loop_scope = session # un único event loop para todo
asyncio_default_test_loop_scope = session
pythonpath = .                               # importa app.* y conftest directo
testpaths = tests
addopts = -q
```

Las dos opciones de loop en **session** evitan el *loop-mismatch* entre fixtures
(testcontainers/asyncpg) y tests; es la razón por la que se requiere
`pytest-asyncio==0.26.0` (las 0.24 no soportan `asyncio_default_test_loop_scope`).

### Qué cubren los casos backend

| Archivo | Casos | Invariantes |
| --- | --- | --- |
| `test_rate_limits.py` | B1–B4 | 1er mensaje pasa y persiste (user+assistant, contador día 1); **5º mensaje diario → 429**; **stream con cuota agotada → 429 plano** (no evento SSE error); **conversación sin turnos → 429**. |
| `test_streaming.py` | B5–B10 | SSE feliz (meta→tokens→done, `iterations_used/remaining`); fallo del provider → evento `error` + **rollback sin cobrar**; respuesta vacía → `error` + rollback; unidad de `_sse`/`_verify_stream_response`. **B9**: desconexión del cliente mid-stream (task cancelada) → **libera el semáforo**, devuelve la cuota y **no persiste el parcial**. **B10**: el slot del semáforo se libera tras un stream exitoso (regresión de leak). |
| `test_auth_ownership.py` | B9–B10 | 401 sin token o con token inválido; 404 para conversación ajena (GET/PATCH/DELETE) y sin fuga en la lista del dueño. |
| `test_sanitization.py` | B11, B11b, B11c | HTML limpiado y `raw_content` auditado; inyección neutralizada; contenido que queda vacío → 400. |
| `test_conversation_crud.py` | B12 | CRUD completo (crear/listar/renombrar/borrar), título por defecto, título vacío → 422, ids inexistentes → 404. |
| `test_auth_e2e.py` | A1–A3 | **E2E del flujo de auth**: ciclo completo anónimo → registro (upgradea la MISMA cuenta) → `/me` → logout (cuenta nueva) → login (vuelve a la registrada) → persistencia; login con credenciales incorrectas → 401 sin cookie; email duplicado → 409. |
| `test_observability.py` | 11 | `/health` (liveness sin DB) y `/ready` (readiness con `SELECT 1`; 503 si la DB cae); `X-Request-ID` generado/propagado/único; log `http_request` con `duration_ms` + `request_id`; `JsonFormatter` válido; **duración del log = stream completo** (provider que duerme 100 ms ⇒ `duration_ms ≥ 80`, imposible con `BaseHTTPMiddleware`); `/metrics` expone counters/histogramas/gauge. |

Otros archivos de la suite (fuera de la numeración B): `test_register_login.py`
(7), `test_device_session.py` (5), `test_cookies.py` (8), `test_ai_guardrails.py`
(13), `test_fallback_provider.py` (14), `test_migrations.py` (1) — cubren
registro/login manual, sesión de dispositivo, cookies por entorno,
guardrails del proveedor, circuit breaker/resiliencia de IA y que las
migraciones de Alembic aplican sobre un esquema limpio.

`test_fallback_provider.py` cubre el **circuit breaker** (`FallbackProvider`):
- `agenerate`/`astream` usan el fallback solo ante errores **reintentables**
  (`429`, `5xx`, timeouts); un `400`/`401` **no** activa cooldown ni fallback.
- Cooldown: el primario se reintenta después del período y se marca `healthy`.
- Streaming: **no hay fallback una vez emitido el primer token** (propaga el
  error); sí lo hay si falla antes del primer chunk.
- `_is_retryable_error`, valores por defecto y que el código muerto
  (`_pick_provider`, bloques finales inalcanzables) ya no exista.

### E2E de auth (`test_auth_e2e.py`)

Un flujo "de extremo a extremo" de autenticación sobre la app real in-process
(mismo `client` de `conftest.py`, sin browser ni servidor en un puerto):

1. `POST /auth/anonymous` → sesión anónima con cookies `device_id` + `access_token`.
2. `POST /auth/register` con esas cookies → upgradea la **misma** cuenta anónima
   (el `anonymous_id` no cambia) y entrega la cookie de sesión del usuario registrado.
3. `GET /auth/me` con la cookie del registro → usuario registrado.
4. `POST /auth/logout` → genera una cuenta anónima **nueva** (mismo dispositivo).
5. `POST /auth/login` con las credenciales → vuelve a la cuenta registrada original.
6. Se verifica la persistencia: 1 fila registrada + 1 anónima huérfana del logout.

**Gotcha**: `httpx.AsyncClient` mantiene un **cookie jar** que reenvía solo las
cookies de respuestas previas — el helper `_request` de este archivo hace
`client.cookies.clear()` antes de cada request para que el único canal de cookies
sea el header `Cookie` explícito (si no, `/me` sin cookie devolvería 200 en lugar
de 401 por reutilizar la sesión anterior).

### Gotchas de backend (dónde muerde si tocás algo)

- **Sesiones leak + row-locks = hang**: bajo `ASGITransport`, Starlette no siempre
  reanuda el generador `yield` de una dependencia tras un `StreamingResponse`.
  La sesión del request quedaba abierta y sus `FOR UPDATE` bloqueaban el
  `TRUNCATE`/`DROP` del teardown. No quitar el cierre de sesiones de
  `_configure_app`.
- **Identity map de la sesión `db`**: el `User` del fixture queda cacheado; releer
  contadores desde la misma sesión devuelve el objeto viejo (falsos 0). Leer
  invariantes de estado con `session_factory()` nueva.
- **B3** responde `429` plano porque el check de cuota corre antes del generador
  SSE.
- **B11**: `bleach` conserva el texto interno de la etiqueta
  (`<script>alert(1)</script>` → `alert(1) hola`); se aserta ausencia de tags.
- **B1**: el orden de filas por `Message.role` es el de la declaración del Enum
  (`user` antes que `assistant`), no alfabético.
- **Semáforo de IA**: `send_message_stream` libera el slot en `finally` con el
  flag `slot_acquired`. Si se libera en los `except` y además en `finally` se
  **sobre-libera**; si se olvida el `finally` se **filtra** el slot (tras 3
  requests exitosos se bloquea toda la IA). B10 es la regresión de ese leak.
- **Desconexión del cliente**: cuando la task del stream se cancela,
  `asyncio.CancelledError` (que hereda de `BaseException`, no de `Exception`)
  atraviesa `FallbackProvider` sin ser capturado por su `except Exception`, y
  `chat_service` hace el rollback de cuota + re-raise. No persistir el parcial
  es intencional (Opción A del plan): el usuario puede reintentar sin costo.

### Resiliencia y observabilidad (fase 3)

Código nuevo (sin dependencias extra, todo stdlib):

- `app/observability/context.py` — request-id por request (`contextvars`).
- `app/observability/logging_config.py` — `JsonFormatter` (prod) / `PlainFormatter`
  (dev), ambos con `request_id`; `configure_logging()` idempotente.
- `app/observability/metrics.py` — registry compatible con Prometheus (counter,
  gauge, histogram; formato texto `0.0.4`).
- `app/observability/middleware.py` — middleware **ASGI puro**
  (`ObservabilityMiddleware`) que reemplaza a `BaseHTTPMiddleware`: inyecta
  `X-Request-ID`, setea el contexto y loguea/metrica recién en el último chunk
  (`more_body=False`) → mide el stream SSE completo, no solo los headers.

Endpoints:

| Endpoint | Propósito | Comportamiento |
| --- | --- | --- |
| `GET /health` | Liveness | `200 {"status":"ok"}` sin tocar la DB. |
| `GET /ready` | Readiness | `SELECT 1`; `200` si la DB responde, `503` si no. |
| `GET /metrics` | Scraping Prometheus | `text/plain; version=0.0.4` con métricas HTTP + IA. |

Métricas expuestas: `http_requests_total`, `http_request_duration_seconds`
(histograma), `http_requests_in_progress`, `ai_provider_requests_total`,
`ai_provider_duration_seconds`, `ai_stream_chunks_total`.

**Circuit breaker en producción**: `get_ai_provider()` ahora **siempre** envuelve
la cadena en `FallbackProvider` (aunque haya un solo proveedor), por lo que el
cooldown/reintento se ejecuta de verdad en prod (antes solo en tests).

---

## 2. Frontend (`frontend/`)

### Cómo correr

```sh
cd frontend
npm ci                 # una vez (o npm install)
npm run test           # vitest run (los 21)
npx vitest run tests/api.test.ts   # un archivo
npx tsc --noEmit       # typecheck (parte del "done")
```

### Configuración

- `vitest.config.ts` — entorno **jsdom**, `setupFiles: ./tests/setup.ts`,
  incluye `tests/**/*.test.{ts,tsx}`, alias `@` → raíz de `frontend/`.
- `tests/setup.ts` — registra matchers de `@testing-library/jest-dom/vitest`,
  `cleanup()` tras cada test, shim de `scrollIntoView` (jsdom no lo implementa) y
  `restoreAllMocks`/`unstubAllGlobals`.
- `package.json` → script `"test": "vitest run"`.

### Qué cubren los 21 casos

| Archivo | Tests | Qué verifican |
| --- | --- | --- |
| `tests/api.test.ts` (8) | Parser SSE | `streamChatMessage` unitario: meta→tokens→done en orden + `onToken`; header `Authorization`/`Content-Type` y body; **evento partido entre chunks** (buffer); evento `error` → `ApiError`; respuestas no-ok (429) con y sin body JSON; stream que termina sin `done` → `ApiError`. |
| `tests/chat-context.test.tsx` (4) | C1–C3 + límite | **C1**: envío feliz → bubble de typing acumula tokens y `replaceTurn` persiste ids reales y contadores. **C2**: el stream falla → **fallback al endpoint JSON** que actualiza contadores; y cuota diaria 0 → no envía y muestra error. **C3**: fallan stream+JSON → burbuja de error (`isError`) y `retryLastMessage()` reenvía el último mensaje con éxito. |
| `tests/chat-messages.test.tsx` (4) | Render | Estado vacío (sugerencias → `sendMessage`); markdown en el bubble (h1/listas/código/negrita/link); burbuja de error → botón **Reintentar**; bubble de typing con cursor pulsante. |
| `tests/chat-input.test.tsx` (5) | UI | Envío con Enter limpia el input; **C4**: límite diario 0 → input/botón deshabilitados + placeholder y aviso; límite de turnos agotado → bloqueado; hints de uso restantes. |

### Estrategia de mocks

- **Parser SSE** (`api.test.ts`): stub de `fetch` global con
  `vi.stubGlobal("fetch", ...)` devolviendo un `Response` con
  `ReadableStream` de chunks (permite cortar eventos a mitad de JSON).
  Antes se cargan `localStorage` (`techbot_access_token`).
- **ChatContext** (`chat-context.test.tsx`): `vi.mock("@/context/user-context")`
  (stub de `useUser`) y `vi.mock("@/lib/api")` **con `importOriginal`**, para
  conservar la clase real `ApiError` (el catch del provider hace
  `instanceof ApiError`). El harness usa un componente `Probe` que hace
  `useChat()` y expone las piezas a asertar por `data-testid`. El stream se
  controla con la impl del mock: se guarda `onToken` y se resuelve la promesa a
  mano dentro de `act`.
- **Componentes** (`chat-messages`/`chat-input`): `vi.mock("@/context/chat-context")`
  devolviendo un `useChat` stub controlado via `vi.hoisted()` (se resetea en
  `beforeEach`).

### Gotchas de frontend (asunciones que pican)

- `replaceTurn` usa el `assistantMessage` **final** del resultado, no los tokens
  parciales acumulados — el bubble de typing solo muestra el progreso.
- Tras un fallo, el **mensaje del usuario se conserva**; solo el bubble de typing
  se reemplaza por la burbuja de error.
- react-markdown no renderiza **tablas** sin `remark-gfm` (quedan como texto) —
  el test usa listas/código/links en su lugar.
- El retry (`retryLastMessage`) filtra la burbuja de error y reenvía el contenido;
  no descarta el mensaje del usuario previo.

---

## 3. Agregar un test nuevo (patrones)

**Backend**: escribir `tests/test_<area>.py` con `async def test_bNN_...` usando
las fixtures de `conftest.py` (NUNCA crear tu propio engine/app). Los invariantes
de estado se leen con `session_factory()`. Para inyectar la IA:
`fake_provider(FakeProvider(chunks=[...]))`.

**Backend — flujos de auth o que dependen de cookies**: no reenviar el cookie jar
del `client` ni asumir que viene vacío. Seguí el patrón de `test_auth_e2e.py`:
parseá los `Set-Cookie` con `_cookies_from`, mandalos explícitos por header
`Cookie` y limpiá el jar antes de cada request (`client.cookies.clear()`). El
test cubre el upgrade anónimo → registro y el ciclo completo de sesión.

**Frontend**: `tests/<archivo>.test.tsx`. Preferí testear a través de la UI
(Testing Library: `getByRole`, `userEvent`) y mockeá SOLO los bordes
(`fetch`, `useChat`/`useUser`, `@/lib/api`). Los ids de prueba deben ser
exactos contra el código real — leé el componente antes de asumir strings.

## 4. Verificación completa

```sh
# backend (con Docker Desktop arriba)
cd backend && pytest

# frontend
cd frontend && npm run test && npx tsc --noEmit
```