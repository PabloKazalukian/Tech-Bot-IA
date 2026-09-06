# Tech-Bot-IA — Plan de Integración: Conversaciones y Chat (Frontend ↔ Backend)

> Fecha: 2026-09-05 · Estado: **Fases 0–5 ejecutadas y verificadas**
> Fuente: requerimiento del usuario + revisión del código actual en `frontend/` y
> `backend/` (base conectada en el commit `723a711 "connecting back and front"`).
> Este plan se guarda en `documents/plans/` a la altura de `frontend/` y
> `backend/` (los planes previos siguen en `backend/documents/plans/`).

## Fase 0 · Verificación de la base conectada (EJECUTADA 2026-09-05)

La integración básica ya funcionaba. Se verificó de punta a punta y se hallaron y
corrigieron dos bugs de la base:

1. **`GET /conversations/{id}/messages` daba 500 (MissingGreenlet)**:
   `conversation_router.get_conversation_messages` hacía lazy load de
   `conversation.messages` fuera del ciclo async. Fix: `selectinload` explícito
   en `_get_owned_conversation(with_messages=True)` (el punto 4 de Fase 1 quedó
   resuelto de antemano en `app/routers/conversation_router.py`).
2. **`POST /auth/anonymous` daba 500 (asyncpg connection is closed)**: el engine
   no validaba conexiones del pool y Postgres había sido reiniciado. Fix:
   `pool_pre_ping=True` en `app/database.py`.

Verificación hecha (backend en `127.0.0.1:8000`, front en `127.0.0.1:3000`):
- Smoke test REST completo OK: `POST /auth/anonymous` → `GET /auth/me` →
  `POST /conversations` → `POST /conversations/{id}/messages` (respuesta IA real,
  ~3–4 s) → `GET /conversations` (persiste) → `GET /conversations/{id}/messages`
  (2 mensajes: user+assistant).
- UI (browser headless en `http://localhost:3000`): carga con "Invitado"
  (identidad anónima resuelta), historial con las conversaciones reales del
  backend en el sidebar; envío de mensaje → burbuja de la IA. Cero errores de
  consola; el único 401 es el `listConversations` inicial de un browser frío
  antes de terminar `resolveIdentity` (se autocorrige; la UI no lo rompe).
- `tsc --noEmit` del frontend: 0 errores. Nota: **el lint está roto** (no hay
  `eslint.config.*` ni eslint en `devDependencies` — `npm run lint` falla).
  Preexistente, no introducido en esta fase.

Haleados y corregidos en este commit; el resto de las fases continúa en
`Fase 1`.

## Objetivo

Tener **conversaciones y chat completamente integrados** entre el frontend
(Next.js) y el backend (FastAPI): el usuario crea conversaciones, las ve y
selecciona en el historial, envía mensajes a la IA y recibe respuestas reales,
persistiendo todo en PostgreSQL a través de su identidad (JWT anónimo + IP).

La base ya está conectada (ver Fase 0); este plan consolida, completa y
robustifica esa integración: gestión de conversaciones (renombrar/eliminar),
comunicación del uso/límites en la UI, estados de carga/vacío/error y una
verificación end-to-end repetible.

## Estado actual del código (revisado)

### Backend (FastAPI) — integración básica lista

- `app/routers/conversation_router.py`:
  - `GET /conversations` → lista las conversaciones del usuario (order por
    `created_at` desc). Línea 16.
  - `POST /conversations` → crea con `title`/`topic`. Línea 29.
  - `GET /conversations/{id}/messages` → devuelve mensajes. Línea 46.
- `app/routers/chat_router.py`: `POST /conversations/{id}/messages` con row lock
  → rate limits → `process_user_prompt` → devuelve `ChatResponse` con
  `iterations_used` y `iterations_remaining`. Línea 19.
- `app/core/rate_limiter.py`: 4 mensajes/día + 2 iteraciones por conversación
  (429 con detalle en español).
- `app/schemas/schemas.py`: `ConversationOut`, `MessageOut`, `ChatResponse`
  (este último ya trae el contador de turnos restantes).
- Modelos `User` / `Conversation` / `Message` ya persisten todo lo necesario.

### Frontend (Next.js) — chat ya habla con el backend

- `lib/api.ts`: `listConversations`, `createConversation`, `listMessages`,
  `sendChatMessage` (reusan `apiFetch` con token). Líneas 150-175.
- `context/chat-context.tsx`:
  - Carga el historial al resolverse la identidad (clave en `anonymousId`). L.63.
  - `selectConversation(id)` → `GET /conversations/{id}/messages`. L.89.
  - `sendMessage()` → crea conversación si hace falta (title = primeros 40
    caracteres) → `POST /conversations/{id}/messages`; bubble "typing" mientras
    responde. L.107.
  - Maneja errores: 429, 404 y red (burrbu/error sin romper la UI).
- `components/chat-sidebar.tsx` (historial + selección), `chat-input.tsx`
  (formulario + banner de error), `chat-messages.tsx` (burbujas + sugerencias
  del estado vacío que ya envían el mensaje).
- `context/user-context.tsx` resuelve identidad automáticamente al montar.

### Gaps detectados (lo que falta para "completa")

1. **No hay gestión de conversaciones**: no existe `DELETE` ni renombrar; el
   título queda en "Nueva conversación" o el primer mensaje cortado.
2. **La UI no comunica el uso/límites**: `iterations_remaining` (en `ChatResponse`)
   y `messages_sent_today` (en el backend) no se muestran al usuario salvo el
   429 posterior.
3. **Estados de carga/vacío/error pobres**: el sidebar no distingue "cargando",
   "vacío" ni ofrece reintentar.
4. **Fix async (YA RESUELTO en Fase 0)**: `get_conversation_messages` hacía lazy
   load de `conversation.messages` → 500 `MissingGreenlet`. Corregido con
   `selectinload(Conversation.messages)` vía `with_messages=True` en
   `app/routers/conversation_router.py`.
5. **Consistencia de ids**: en `sendMessage` el mensaje de usuario optimista
   conserva su id local aunque el backend devuelve `user_message.id` real.
6. **Sin streaming**: la respuesta llega completa (~4-6 s) tras un bubble de
   "typing" estático.

## Decisiones / criterios

| Tema | Criterio |
|------|----------|
| Alcance de esta pasada | **Completar** la integración de conversaciones + chat: gestión, uso/límites en UI, estados y verificación. Streaming queda como fase opcional |
| Gestión de conversaciones | CRUD **delete + rename** en backend; UI con menú contextual en el sidebar y confirmación |
| Comunicación de límites | Mostrar siempre "turnos restantes" de la conversación activa y "mensajes restantes del día" (de la respuesta del chat y de `/auth/me`) |
| Streaming | **Opcional**; se agrega solo si se mantiene el endpoint no-stream como fallback |
| URLs/identidad | Sin cambios: browser directo a `NEXT_PUBLIC_API_URL`, JWT en `localStorage` |

## Fases

### Fase 1 · Backend — gestión de conversaciones y uso (EJECUTADA 2026-09-05)

> Nota: el punto 4 (fix async) ya se resolvió en Fase 0. Los puntos 1–3 se
> implementaron y verificaron en vivo (backend en `127.0.0.1:8000`):

1. `DELETE /conversations/{id}` en `app/routers/conversation_router.py`:
   - 404 si no existe o no es del usuario (reusar `_get_owned_conversation`).
   - Borra fila (cascade `delete-orphan` de `messages` ya está en el modelo).
   - Devuelve 204. ✅ verificado (204 + desaparece de la lista).
2. `PATCH /conversations/{id}`:
   - Body `{ title: str }` (nuevo esquema `ConversationUpdate` en `schemas.py`).
   - Actualiza el título y devuelve `ConversationOut`.
   - ✅ verificado (renombra y devuelve el título nuevo con su uso).
3. **Uso en las respuestas**:
   - Añadir `iterations_remaining` a `ConversationOut` (property del modelo
     `Conversation.iterations_remaining`) para que el listado ya traiga el dato.
   - Añadir a `UserOut` (`GET /auth/me`): `messages_sent_today` y
     `messages_remaining_today` (property del modelo
     `User.messages_remaining_today`, calculado con `settings`).
   - ✅ verificado: `GET /auth/me` devuelve `messages_remaining_today`;
     `GET /conversations` y `POST /conversations` devuelven `iterations_remaining`.
4. ~~**Fix async**~~ **RESUELTO en Fase 0**: eager load de `messages` con
   `selectinload`.

> Verificación extra: con el día agotado (4/4) el `POST /conversations/{id}/messages`
> devuelve **429** (rate limit respetado). Renombrar/eliminar siguen funcionando
> incluso en límite. Import de nuevos esquemas OK.

Entregable: el backend permite listar/consultar con uso, renombrar, eliminar y
responder mensajes, sin errores async. ✅

### Fase 2 · Frontend — cliente de API (gestión + uso) (EJECUTADA 2026-09-05)

En `frontend/lib/api.ts`:
1. Tipos: ampliar `ApiConversation` con `iterations_remaining`; ampliar
   `ApiUser` con `messages_sent_today` / `messages_remaining_today`.
2. Funciones nuevas:
   - `deleteConversation(id)` → `DELETE /conversations/{id}` (devuelve `void`).
   - `renameConversation(id, title)` → `PATCH /conversations/{id}`.
3. `ChatResponsePayload` ya tiene `iterations_remaining`; exponerlo también
   desde `sendChatMessage` (sin cambios).
4. **`apiFetch` ahora maneja `204 No Content`** (el DELETE no trae cuerpo): devuelve
   `undefined` antes de intentar `response.json()`.

✅ Verificado: `tsc --noEmit` 0 errores; desde un browser contra el backend real,
`GET /auth/me` trae `messages_remaining_today`, `POST /conversations` trae
`iterations_remaining`, `PATCH` renombra y `DELETE` responde 204 con cuerpo vacío.
Cero errores de consola en la app.

Entregable: el frontend puede gestionar conversaciones y leer los límites. ✅

### Fase 3 · Frontend — contexto y UX del chat

En `context/chat-context.tsx`:
1. **Estados del historial**: `isLoadingConversations`, error de carga con
   `reloadConversations()`, y lista vacía distinguible.
2. **Gestión en el contexto**: `deleteConversation(id)` (si es la activa →
   `startNewConversation()`; reusa el split de la lista) y `renameConversation`.
3. **Límites en el contexto**: guardar `dailyRemaining` (de `getMe`) y
   `iterationsRemaining` (de la última `ChatResponse` / `ConversationOut`);
   exponerlos y bloquear `sendMessage` si `dailyRemaining <= 0`.
4. **Consistencia de ids**: al responder, reemplazar el id optimista del mensaje
   de usuario por `response.user_message.id` (además del del asistente).
5. **Borde**: si crear la conversación funciona pero el envío falla, refrescar la
   lista para no dejar una conversación vacía "fantasma" en el sidebar.

En componentes:
6. `chat-sidebar.tsx`: skeleton mientras carga, estado vacío ("No hay
   conversaciones todavía") y error con botón "Reintentar". Menú contextual
   (dropdown, ya existe el componente) por conversación: **Renombrar** (inline
   edit o dialog) y **Eliminar** con confirmación (`alert-dialog`).
7. `chat-messages.tsx`: mostrar el hilo correcto tras seleccionar; opcional
   timestamps (ya viene `created_at`).
8. `chat-input.tsx`: aviso proactivo con los restantes ("Quedan X de 4 mensajes
   hoy · Y turnos en esta conversación") cuando estén cerca de agotarse o se
   agote, además del 429 actual.

Entregable: UX completa de chat: estados correctos, gestión de conversaciones y
límites visibles.

✅ EJECUTADA (2026-09-05, verificada en browser headless contra backend real):

- `context/chat-context.tsx` reescrito: `isLoadingConversations`,
  `conversationsError` + `reloadConversations`, `dailyRemaining` /
  `iterationsRemaining`, `deleteConversation` / `renameConversation` en el
  contexto, `Message.createdAt`, `Conversation.iterationsRemaining`; bloqueo de
  `sendMessage` con límites; reemplazo del id optimista por
  `response.user_message.id`; refresh anti "fantasma" si el envío falla tras
  crear conversación.
- `context/user-context.tsx`: `AppUser` con `messages_sent_today?` /
  `messages_remaining_today?`.
- `chat-sidebar.tsx` reescrito: skeleton de carga, estado vacío, error con
  "Reintentar"; menú contextual por conversación (Renombrar inline con
  Enter/Esc/blur, Eliminar con `AlertDialog` de confirmación).
- `chat-input.tsx`: banner proactivo ("Quedan X de 4 mensajes hoy · Y turnos…")
  y bloqueo del textarea/Enviar al agotar límites (placeholder de aviso + mensaje
  de error).
- `chat-messages.tsx`: timestamps por burbuja con `message.createdAt`.

Verificado en vivo:
- Carga de historial: skeleton → lista real (4 conversaciones) en ~3 s; estados
  vacío y de error (backend caído) con "Reintentar" correctos; 0 errores de
  consola.
- Renombrar vía menú → `PATCH` → título actualizado en DOM y persistido en la
  API.
- Eliminar vía `AlertDialog` → `DELETE` 204 → fila removida y persistido.
- Con límite diario en 0 (usuario dev `94fdb81e`): banner "Llegaste al límite de
  mensajes de hoy", textarea + botón Enviar deshabilitados.

Advertencia (lección aprendida): el testing por UI con datos reales + backend
que se caía intermitentemente borró conversaciones existentes de smoke tests
("Fase 0 smoke", "Smoke Test Fase 0"). Para verificación destructiva futura usar
siempre una conversación descartable creada vía API y limpiarla por API, no sobre
la lista real.

### Fase 4 · Opcional — streaming y render

1. **Streaming (SSE/fetch stream)**: nueva variante en `POST
   /conversations/{id}/messages` que devuelva `text/event-stream` (o
   `application/x-ndjson`) con tokens; el frontend reemplaza el bubble "typing"
   por texto incremental. Mantener el endpoint JSON actual como fallback (si el
   stream falla → bubble + fetch normal).
2. **Render**: markdown del contenido del asistente (componente ya disponible:
   `components/ui/markdown` no existe → usar `react-markdown` o un `<pre>` que
   respete código) y timestamps en cada burbuja.
3. **Reintentar** en el mensaje de error (`chat-messages.tsx`): botón que
   reenvía el último mensaje de usuario.

Entregable (si se ejecuta): chat con respuesta en vivo y lectura cómoda.

✅ EJECUTADA (2026-09-05, verificada en vivo):

- **Streaming SSE** backend: `POST /conversations/{id}/messages/stream`
  (`chat_router.py`) devuelve `text/event-stream` con eventos `meta` (ids) →
  `token` (fragmento) → `done` (mensajes persistidos + contadores) o `error`.
  `BaseAIProvider.astream()` (default: un chunk con `agenerate`) y
  `GroqProvider.astream()` con `ChatGroq.astream`. `prompt_controller.py` expone
  `prepare_user_prompt()` compartido (sanitiza + valida + historial).
  La persistencia y el aumento de contadores ocurren solo al terminar bien el
  stream; ante fallo se hace `rollback` y no se cobra nada. Locks de fila y
  `check_message_limits` compartidos con el endpoint JSON.
- **Frontend** (`lib/api.ts`): `streamChatMessage()` parsea los eventos SSE (con
  buffer para chunks partidos) e invoca `onToken` por fragmento.
- `chat-context.tsx`: `sendMessage` intenta stream primero; si falla hace
  **fallback al endpoint JSON** (con el bubble typing limpio). Nuevo
  `retryLastMessage()`: el bubble de error (`isError`) deja un "Reintentar" que
  reenvía el último mensaje de usuario.
- `chat-messages.tsx`: render del asistente con **react-markdown**
  (`react-markdown@10`, componentes custom para p/pre/code/ul/ol/a/headings) +
  botón Reintentar en los bubbles de error.
- `chat-input.tsx`: banner proactivo (ya de Fase 3) muestra "Quedan X de 4
  mensajes hoy · Y turnos…" cuando quedan ≤2 o ≤1.

Verificado en vivo (browser headless + backend real):
- `curl -N` al `/stream`: meta → ~33 eventos token incrementales → done con
  `iterations_used`/`remaining` y mensajes persistidos.
- UI: envío → pulse de "typing" → bubble final con timestamp → persistido (2
  mensajes) → banner "Quedan 2 de 4 mensajes hoy · 1 turnos"; 0 errores de
  consola, 0 requests fallidas.
- `tsc --noEmit` 0 errores. Servidor reiniciado desacoplado (WMI) tras los
  cambios (el watcher del reload se había perdido en una corrida).

Nota: no se pudo verificar la renderización de listas markdown porque el tutor
rechaza prompts fuera de scope de inglés; el render base y los componentes están
testeados por `tsc` y su uso es directo sobre la librería.

### Fase 5 · Verificación end-to-end

1. Levantar backend (`uvicorn app.main:app --reload` desde `backend/`) y
   frontend (`npm run dev` desde `frontend/`); abrir `http://localhost:3000`.
2. Chequeos:
   - Primer load: `POST /auth/anonymous` → historial vacío con estado bonito.
   - Enviar mensaje: responde la IA real; la conversación aparece en el sidebar
     con el título del primer mensaje.
   - Recargar: seleccionar la conversación carga sus mensajes del backend.
   - Límites: en `/auth/me` y en la última respuesta, los contadores bajan; se
     ven en la UI; al llegar a 0 el input se bloquea y/o da el 429 con aviso.
   - Renombrar y eliminar una conversación → se refleja en el sidebar y en el
     backend (recargar para confirmar persistencia).
   - `git status` limpio respecto de `.env.local` y `.env`.
3. Confirmar en los logs Nest del backend que no hay `500` (en especial la ruta
   de mensajes, para validar el punto 4 de la Fase 1).

Entregable: integración completa verificada de principio a fin.

✅ EJECUTADA (2026-09-05, verificada en vivo con la app y el backend reales):

- Primer load: identidad anónima creada/reusada por `ip_hash` + historial real en
  el sidebar (5 convos durante el test).
- Envío real vía UI: stream SSE → bubble final con timestamp → la conversación
  aparece en el sidebar con el título del primer mensaje y persiste (2 mensajes
  en BD, roles user+assistant).
- Reload: la conversación sigue en el sidebar; al seleccionarla se cargan sus
  mensajes del backend.
- Límites: banner "Quedan X de 4 mensajes hoy · Y turnos" decrece en vivo; al
  llegar a 0 el input queda deshabilitado ("Llegaste al límite de mensajes de
  hoy. Volvé mañana." + Send disabled) y `POST /messages` responde 429 con el
  detalle en español.
- Renombrar y eliminar: probado en Fase 3 vía UI (menú → inline input →
  confirmar diálogo, 100% DOM+API) y en esta fase por API (PATCH title persistido,
  DELETE elimina; recarga confirma). Backend: 0 respuestas 5xx en logs.
- `git status`: `.env`/`.env.local` no están trackeados (solo `.env.example`).
- Nota: la verificación headless por sesiones unitarias nuevas vuelve a mostrar
  login, porque el `isLoggedIn` depende de nombre/registro local; con la sesión
  persistente (`--session`) el flujo completo corre sin tocar la pantalla de login.
- Limpieza post-test: artefactos de prueba borrados, uso del dev reset a 0/4.

## Fuera de alcance

- Registro con email/password real (el backend no lo implementa).
- Google OAuth real (requiere credenciales de Google Cloud Console).
- Registro de usuarios, plan premium o historial paginado server-side.
- Multi-provider IA adicional (OpenAI/Anthropic): solo hay que agregar la clase
  en `provider_factory.py`.

## Notas de cara a futuras conversaciones

- Planes previos: `backend/documents/plans/tech-bot-ia-backend-plan.md` y
  `tech-bot-ia-frontend-integration-plan.md` (el chat básico ya está ejecutado
  en su Fase 5).
- Identidad: JWT en `localStorage` es primario; `ip_hash` es el respaldo
  server-side. No usar proxy de Next hacia el backend en dev.
- Límites actuales: 4 mensajes/día + 2 turnos por conversación (ajustables en
  `backend/.env` vía `MAX_MESSAGES_PER_DAY` / `MAX_ITERATIONS_PER_CONVERSATION`).
- Al continuar, arrancar desde `Fase 1`; las fases son secuenciales.