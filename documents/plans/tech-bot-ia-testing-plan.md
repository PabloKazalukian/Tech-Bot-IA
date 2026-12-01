# Tech-Bot-IA — Plan de Implementación de Tests Automatizados

> Fecha: 2026-09-05 · Estado: **Fases A, B y C implementadas y verdes (`pytest`: 57 passed · `npm run test`: 21 passed)**
> Alcance: backend (FastAPI/SQLAlchemy async/Postgres) y frontend (Next 16/React 19).
> Estrategia de datos de test: **contenedor Postgres desechable vía Docker**
> (testcontainers-python), sin tocar la base de desarrollo.
> Contexto: hoy se completó la integración conversaciones+chat (Fases 0–5) con
> verificación manual. No existe ningún test automatizado en el repo.

## Situación actual (verificada)

- Backend: cero `test_*.py`/`conftest.py`; sin `pytest.ini` ni `requirements-dev`.
- Frontend: cero `*.test.*`/`*.spec.*`/`vitest.config.*`/`playwright.config.*`;
  `package.json` sin script de test.
- `requirements.txt` ya incluye `httpx` (base para el cliente de test async).
- Docker CLI presente (29.7.2); **Docker Desktop debe estar correndo al ejecutar
  los tests** (aletargado/hasta el momento del plan).

## Objetivo

Dejar una red de protección automatizada que verifique los invariantes que hoy se
validaron a mano, corriendo **offline** (sin red a Groq) y sin tocar los datos ni
el código de la app en ejecución:

1. Límites: 4 mensajes/día, 2 turnos por conversación → 429/bloqueo.
2. Streaming SSE: feliz (meta→tokens→done) y con fallo del provider/en respuesta
   vacía → `error` + rollback ("no se cobra si falla").
3. Auth/ownership: 401 sin token; 404 para conversación ajena.
4. Sanitización del input antes de persistir.
5. CRUD de conversaciones + unidad (formato SSE, verificación de respuesta).
6. Frontend: streaming/fallback/reintento del `chat-context` y render markdown.

## Estrategia general

- **Datos de test**: `testcontainers[postgres]` levanta un Postgres desechable por
  sesión de pytest (puerto aleatorio, auto-limpieza al final). Cada corrida crea y
  dropea esquemas con `Base.metadata.create_all/drop_all` sobre ese engine.
- **No mezclar loops async**: cliente `httpx.AsyncClient` + `ASGITransport` +
  `pytest-asyncio` (NUNCA el `TestClient` síncrono).
- **Sin red a la IA**: `FakeProvider` stubbeado sobre `get_ai_provider()` (línea de
  inyección dentro del generador SSE → fácil de reemplazar).
- **App real**: se ejecuta la `app` de `app.main` con `dependency_overrides`
  para `get_db` (engine de test) y `get_current_user` (usuario fixture).
- **Meta**: cero cambios al código de runtime de la app; si alguno fuera
  estrictamente necesario, se registra explícitamente como excepción y se valida
  con el usuario antes.

## Estado de implementación (2026-09-05)

✅ **Fases A, B y C implementadas y ejecutadas**: `pytest` → **57 passed**
(con Docker Desktop arriba) + `npm run test` (frontend) → **21 passed** +
`npx tsc --noEmit` limpio. Archivos: `backend/requirements-dev.txt`,
`backend/pytest.ini`, `backend/tests/conftest.py`, `test_rate_limits.py`,
`test_streaming.py`, `test_auth_ownership.py`, `test_sanitization.py`,
`test_conversation_crud.py`, `test_auth_e2e.py` (agregado después del plan);
`frontend/package.json`, `frontend/vitest.config.ts`,
`frontend/tests/setup.ts`, `frontend/tests/api.test.ts`,
`frontend/tests/chat-context.test.tsx`, `frontend/tests/chat-messages.test.tsx`,
`frontend/tests/chat-input.test.tsx`.

Desviaciones/lecciones anotadas de la implementación:

- **`pytest-asyncio==0.26.0`** (no 0.24): única versión que soporta
  `asyncio_default_test_loop_scope`. Config final: `asyncio_mode = auto` +
  **loop de sesión único** para fixtures y tests (evita el loop-mismatch de
  asyncpg entre fixtures y tests).
- **Dependencia `yield` + `StreamingResponse` bajo `ASGITransport`**: Starlette
  no siempre reanuda el generador de `get_db` tras un stream → la sesión del
  request queda abierta y sus row-locks (`FOR UPDATE`) **bloquean el
  `TRUNCATE`/`DROP` posterior** (hang en teardown). Fix: `_configure_app`
  trackea las sesiones de request y las cierra en teardown.
- **Engine de test con `NullPool`** (evita GC-warnings de conexiones huérfanas).
- **Identity map de la sesión fixture**: el `User` creado por el fixture queda
  cacheado en la sesión → releer contadores desde la misma sesión devuelve el
  objeto viejo (daba falsos 0). Los invariantes de estado se leen con una
  sesión NUEVA (`session_factory`).
- B3 (stream con cuota agotada): el check ocurre antes del generador → responde
  **HTTP 429 plano** (no evento SSE `error`). Corregido el caso en el plan.
- B11: `bleach` con `strip=True` conserva el **texto interno** de la etiqueta
  (`<script>alert(1)</script>` → `alert(1) hola`); se aserta que no queden tags.
- B1: orden de filas por `Message.role` (Enum) = declaración (`user` antes que
  `assistant`), no alfabético.

## Fase A · Infraestructura backend (entrega ~½ día)

Archivos a crear:

- `backend/requirements-dev.txt` — `pytest`, `pytest-asyncio`, `testcontainers[postgres]`,
  (`pytest-cov` opcional).
- `backend/pytest.ini` — `asyncio_mode = auto`, `testpaths = tests`, `addopts = -q`.
- `backend/tests/conftest.py` — fixtures:
  - `postgres` (session): `PostgresContainer("postgres:16-alpine")` → URL
    `postgresql+asyncpg://…` (verificar driver/param en implementación), start/drop.
  - `engine`/`session_maker` (session): boundeado al contenedor; `create_all`/`drop_all`.
  - `app` (session): `app.main.app` con overrides para `get_db` y `get_current_user`.
  - `client` (function): `httpx.AsyncClient(transport=ASGITransport(app))`.
  - `current_user_factory` / fixture `user`: usuario anónimo de test (IDs fijos).
  - `fake_provider` (function): `monkeypatch` sobre `app.routers.chat_router.get_ai_provider`;
    variantes `ok` (chunks deterministas), `raises_mid` (falla a la mitad), `empty`
    (devuelve vacío/espacios).
  - Config de límites vía `monkeypatch` sobre `app.config.settings` para que cada
    test elija el escenario sin depender de `.env`.

## Fase B · Casos backend (entrega ~½–1 día)

`backend/tests/test_rate_limits.py`
- B1. Usuario 0/4: un envío pasa, contadores incrementan.
- B2. 5º mensaje del día → **429** en `POST /messages` con detail en español.
- B3. En `POST /messages/stream` con cuota agotada → **HTTP 429 plano** (el
  chequeo corre antes del generador) y **cero filas**; son `conversation` y
  `usuario` intactos.
- B4. Turnos: conversación a 2/2 → 3er envío → **429** (aunque quede cuota diaria).

`backend/tests/test_streaming.py`
- B5. Feliz: secuencia de eventos `meta` → `token`* → `done`; 2 mensajes
  persistidos (roles user/assistant); incrementos correctos;
  `iterations_remaining` exacto.
- B6. `fake_provider.raises_mid` → evento `error`, **0 filas**, contadores sin
  cambios (el invariante clave "no se cobra si falla").
- B7. `fake_provider.empty` → idem con 502 interno (`_verify_stream_response`),
  rollback.
- B8. Unidad: `_sse()` formatea `data: {json}\n\n`; `_verify_stream_response`
  acepta texto ok y rechaza vacío/solo espacios.

`backend/tests/test_auth_ownership.py`
- B9. Sin token → 401. Token inválido → 401.
- B10. GET/POST sobre conversación de otro usuario → **404** (no 403).

`backend/tests/test_sanitization.py`
- B11. `prepare_user_prompt` con `<script>alert(1)</script>` → se persiste
  contenido limpio; `raw_content` se guarda solo cuando fue sospechoso/diferente.

`backend/tests/test_conversation_crud.py`
- B12. create/list/rename/delete + 404s y validación de título.

`backend/tests/test_concurrency.py` (opcional, estirable)
- B13. Dos POSTs simultáneos en el último hueco de cuota → solo uno pasa
  (behavior de `_lock_conversation_and_user`). Marcado como flaky-potencial.

## Fase C · Frontend (entrega ~½ día, posterior)

✅ **Implementada y verde (2026-09-05)**: `npm run test` → **21 passed**, `npx tsc --noEmit` sin errores.

- devDeps agregadas: `vitest@5.0.0`, `@vitejs/plugin-react@6.1.1`, `jsdom@29.1.1`,
  `@testing-library/react@16.3.3`, `@testing-library/jest-dom@7.0.1`,
  `@testing-library/user-event@14.6.7`. Script `"test": "vitest run"`.
- `vitest.config.ts` (jsdom, `tests/setup.ts` con jest-dom + cleanup + shim
  `scrollIntoView`) + alias `@` → raíz de `frontend/`.
- `frontend/tests/api.test.ts` (8 casos): parser SSE (meta→tokens→done), header
  `Authorization`, buffer entre chunks (evento partido a mitad de JSON), evento
  `error` → `ApiError`, 429 plano y con `detail` JSON, stream sin `done` → `ApiError`.
- `frontend/tests/chat-context.test.tsx` (4 casos): C1 envío ok (typing acumula
  tokens + `replaceTurn` persiste ids reales + contadores), C2 fallback JSON y
  cuota diaria 0 (sin envío + error), C3 burbuja `isError` → `retryLastMessage`
  reenvía.
- `frontend/tests/chat-messages.test.tsx` (4 casos): estado vacío (sugerencias →
  `sendMessage`), markdown (h1/listas/código/negrita/link), error → Reintentar,
  typing con cursor pulsante.
- `frontend/tests/chat-input.test.tsx` (5 casos): envío con Enter limpia input,
  C4 límite diario 0 → bloqueado + placeholder, límite de turnos → bloqueado,
  hints de uso restantes.
- Notas de implementación:
  - react-markdown no trae tablas sin `remark-gfm` (se renderizan como texto); el
    caso de tablas quedó fuera del test.
  - En `chat-context`: `replaceTurn` usa el `assistantMessage` final del resultado
    (no los tokens parciales acumulados); tras un fallo el mensaje del usuario se
    conserva y solo se reemplaza el bubble de typing por la burbuja de error.
  - Los tests del contexto mockean `@/context/user-context` y `@/lib/api` con
    `importOriginal` (mantiene `ApiError` real para el `instanceof` del catch).

## Fase D · CI opcional (no incluida salvo pedido)

- GitHub Actions: job backend = service postgres (o testcontainers en runner),
  paso `pip install -r requirements-dev.txt && pytest`; job frontend =
  `npm ci && npm run test && npx tsc --noEmit`.

## Condiciones previas y reglas

- **Docker Desktop corriendo** antes de `pytest` (daemon en `dockerDesktopLinuxEngine`).
  Si el contenedor no puede levantarse, la suite falla con error claro (no silencioso).
- Los tests backend **no requieren red** externa: todo pasará por `FakeProvider`.
- Los tests **no tocan** la base de desarrollo ni datos reales del usuario dev.
- Tras cada fase, correr y dejar verde: `pytest` (backend) y `npm run test` +
  `npx tsc --noEmit` (frontend). ESLint sigue roto preexistente (fuera de alcance).

## Criterio de "done"

1. `pytest` verde en local (con Docker Desktop arriba) cubriendo B1–B12.
2. `npm run test` verde cubriendo C1–C4 (+ parser SSE).
3. `git status`: se agregan únicamente archivos de tests/config; ningún cambio a
   código runtime sin excepción documentada.
4. Plan actualizado con el resultado real (✅/notas) tras cada fase.

## Riesgos

- `docker pull` inicial lento (primera corrida).
- Detalles del URL de asyncpg en `PostgresContainer.get_connection_url()`: verificar
  en implementación (`driver="asyncpg"` o tratar `postgresql://`→`postgresql+asyncpg://`).
- Flakiness de la raza B13 (por eso queda opcional).
- If Docker Desktop no está encendido, la fase A se nota al instante.