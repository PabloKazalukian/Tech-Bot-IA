# Tech-Bot-IA — Cómo funcionan los tests

> Estado 2026-09-05: **backend `pytest`: 14 passed** · **frontend `vitest`: 21 passed** · `tsc --noEmit` limpio.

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
pytest                          # los 14
pytest -k b1                    # solo los de "b1"
pytest -k "b5 or b6"            # streaming
pytest tests/test_streaming.py  # un archivo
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
deterministas (`["Hola", " desde", " el test"]`) o `fail=True` para simular
fallos del proveedor.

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

### Qué cubren los 14 casos

| Archivo | Casos | Invariantes |
| --- | --- | --- |
| `test_rate_limits.py` | B1–B4 | 1er mensaje pasa y persiste (user+assistant, contador día 1); **5º mensaje diario → 429**; **stream con cuota agotada → 429 plano** (no evento SSE error); **conversación sin turnos → 429**. |
| `test_streaming.py` | B5–B8 | SSE feliz (meta→tokens→done, `iterations_used/remaining`); fallo del provider → evento `error` + **rollback sin cobrar**; respuesta vacía → `error` + rollback; unidad de `_sse`/`_verify_stream_response`. |
| `test_auth_ownership.py` | B9–B10 | 401 sin token o con token inválido; 404 para conversación ajena (GET/PATCH/DELETE) y sin fuga en la lista del dueño. |
| `test_sanitization.py` | B11, B11b, B11c | HTML limpiado y `raw_content` auditado; inyección neutralizada; contenido que queda vacío → 400. |
| `test_conversation_crud.py` | B12 | CRUD completo (crear/listar/renombrar/borrar), título por defecto, título vacío → 422, ids inexistentes → 404. |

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