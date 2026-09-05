# Tech-Bot-IA — Plan de Integración Frontend ↔ Backend (EnglishDevBot)

> Fecha: 2026-09-05 · Estado: ejecutado (identidad + chat conectado)
> Fuente: requerimiento del usuario + revisión del frontend (plantilla Next.js de v0) y del
> backend FastAPI ya ejecutado (`tech-bot-ia-backend-plan.md`).

## Objetivo

Conectar el frontend (Next.js, hoy 100% mock) con el backend FastAPI para que el usuario
**no pierda su identidad** entre una sesión y otra:

1. Al abrir la app, el frontend pregunta **¿estás logueado?** (hay JWT válido en localStorage).
2. Si NO lo está, delega en el backend `POST /auth/anonymous`, que revisa la IP:
   - si la IP ya tiene usuario → devuelve su `access_token` + `anonymous_id` (reutiliza),
   - si no → crea el usuario y devuelve el `id` nuevo.
3. Con ese token, la app queda lista para trabajar.

Fuera de alcance de esta pasada en el plan original: el chat. **Nota: el chat quedó conectado
en Fase 5 (ver abajo).**

## Estado actual de los proyectos

### Backend (FastAPI) — ya implementado y verificado

- Auth anónimo con JWT (`POST /auth/anonymous`) + `GET /auth/me` (+ OAuth Google opcional).
- Identidad por IP: columna `User.ip_hash` (SHA-256 de IP + salt, nunca IP cruda).
- Límites: 4 mensajes/día totales + 2 iteraciones por conversación.
- IA: Groq, modelo `openai/gpt-oss-120b` (el anterior `llama-3.3-70b-versatile` fue retirado de
  la cuenta → 404 `model_not_found`).
- CORS ya permite `http://localhost:3000`. Logs estilo Nest via middleware.

### Frontend (Next.js 16 / React 19 / TS / Tailwind) — 100% mock

- `context/user-context.tsx`: `login()` simulado, sin llamadas al backend.
- `context/chat-context.tsx`: conversaciones hardcodeadas, respuestas tipo "lorem ipsum".
- Páginas: `/` (chat), `/login` (form email/password mock), `/profile`. Enlace a `/register` sin página.
- `Header`/`Profile` dependen del mock de `user-context`.
- No existe `.env` local; alias de imports `@/*`.

## Decisiones tomadas con el usuario

| Tema | Decisión |
|------|----------|
| Alcance de esta pasada | **Solo identidad de usuario** (auth anónimo + login + header + perfil). El chat sigue mock |
| Arquitectura de llamadas | **Directo del browser a `http://localhost:8000`** (CORS ya listo). NO usar proxy Next para no romper la IP real del `ip_hash` |
| URL del backend | `NEXT_PUBLIC_API_URL` en `frontend/.env.local` (gitignored) |
| Token | Guardado en `localStorage` bajo `techbot_access_token` |
| Página `/login` | Botón **"Continuar con Google"** (OAuth, 501 sin credenciales) + **form email/password mock** (solo UI, guarda nombre en localStorage, no llama al backend) |
| Flujo de identidad | JWT primario; si no hay token o es inválido → el backend resuelve por `ip_hash` o crea |

## Fases

### Fase 1 · Entorno y cliente HTTP

1. Crear `frontend/.env.local` (ya ignorado por git, ver `.gitignore` → `.env*.local`):
   ```
   NEXT_PUBLIC_API_URL=http://localhost:8000
   ```
2. Crear `frontend/lib/api.ts`:
   - `getToken()` / `storeToken(token)` / `clearToken()` → `localStorage`.
   - `apiFetch<T>(path, options)`:
     - base URL desde `NEXT_PUBLIC_API_URL` (default `http://localhost:8000`),
     - agrega `Authorization: Bearer <token>` si existe,
     - devuelve JSON o lanza error tipado con `status`.
   - `getMe()` → `GET /auth/me` (necesita token).
   - `resolveIdentity()` → flujo del objetivo:
     1. si hay token → `getMe()` → `{ user, token }` (identificado),
     2. si no hay token o `401` → `POST /auth/anonymous` **sin header** → `storeToken()` para
        el token devuelto → `{ user, anonymousId }`.
   - `linkGoogle()` → `window.location.href = ${API}/auth/google/login?token=${token}`.
   - Tipos: `ApiUser` (`id`, `anonymous_id`, `email`, `display_name`, `is_registered`).

Entregable: el frontend puede llamar al backend con token.

### Fase 2 · Identidad en el front (context)

3. Reescribir `context/user-context.tsx`:
   - Nuevo estado `status: "loading" | "ready"`.
   - `user: ApiUser | null`.
   - En el **primer render** (`useEffect` al montar) ejecuta `resolveIdentity()`.
   - `isRegistered` se deriva de `user.is_registered`.
   - `login(email)` → **mock solo-UI**: guarda un `display_name` en localStorage
     (ej. `techbot_mock_display_name`), no llama al backend.
   - `logout()` → `clearToken()` + borra el nombre mock → vuelve a `loading` y re-ejecuta
     `resolveIdentity()` (queda anónimo; el backend reusa/crea por IP).
   - Exponer `anonymousId` por comodidad de la UI.

Entregable: la app nace con identidad resuelta (registrada o anónima) automáticamente.

### Fase 3 · UI integrada

4. `app/layout.tsx`: agregar componente cliente `Providers` que monta `UserProvider` a nivel
   **raíz** (hoy cada página crea el suyo → la identidad se perdería al navegar a `/login` o
   `/profile`).
5. `app/page.tsx`: quitar el `UserProvider` local; en mount leer `?access_token=` (vuelta del
   callback de Google) → `storeToken()` + `getMe()`.
6. `components/header.tsx`:
   - `status === "loading"` → skeleton/placeholder.
   - anónimo → "Invitado" con la inicial del `anonymous_id`.
   - registrado → avatar + `display_name`/email (dropdown con perfil y cerrar sesión).
7. `app/login/page.tsx`:
   - Botón "Continuar con Google" → `linkGoogle()` (si faltan credenciales el backend da 501
     → mostrar aviso).
   - Conservar el form email/password **mock** (guarda nombre y redirige a `/`).
8. `app/profile/page.tsx`:
   - Mostrar datos reales: `id`, `anonymous_id`, `email`, `display_name`, `is_registered`.
   - Botón "Cerrar sesión" → `logout()` → redirige a `/`.

Entregable: navegación completa con identidad persistente.

### Fase 4 · Verificación end-to-end

9. Levantar backend (`uvicorn app.main:app --reload` desde `backend/`) y frontend
   (`npm run dev` desde `frontend/`), browser en `http://localhost:3000`.
10. Chequeos:
    - Primer load → en los logs Nest del backend: `POST /auth/anonymous` (crea o reusa en
      base al `ip_hash`) y luego `GET /auth/me`.
    - Recargar la página → solo `GET /auth/me` (mismo token de localStorage).
    - Borrar localStorage → de nuevo `POST /auth/anonymous`, pero el usuario es **el mismo**
      (reutilizado por IP): verificarlo en `/profile` (mismo `anonymous_id`).
    - `git status` limpio respecto de `/frontend/.env.local` (no se trackea).

Entregable: identidad estable entre sesiones, sin fricción.

### Fase 5 · Chat conectado al backend (ejecutada)

- `lib/api.ts`: `listConversations()`, `createConversation()`, `listMessages()`,
  `sendChatMessage()` (reusan `apiFetch` con el token).
- `context/chat-context.tsx`: reescrito contra el backend —
  - carga el historial al resolverse la identidad (clave en `anonymousId`),
  - `selectConversation(id)` → `GET /conversations/{id}/messages`,
  - `sendMessage()` → crea la conversación si es nueva (title = primer mensaje) →
    `POST /conversations/{id}/messages`; bubble "typing" mientras responde la IA,
  - manejo de errores: 429 (límite diario / de conversación), 404 y red → burbuja de
    error + banner en el input (no rompe la UI).
- UX: sugerencias del estado vacío ahora envían el mensaje; banner de error en `chat-input`.
- Verificado e2e: mensaje real a Groq (respuesta ~4-6 s), conversaciones persistentes por
  usuario/IP, cero errores de consola.

Queda como futuro:
- Google OAuth real (requiere `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` en Google Cloud Console).
- Página `/register` (hoy es un enlace muerto).

## Fuera de alcance

- ~~Chat conectado al backend~~ (ejecutado en Fase 5).
- Registro por email/password real (el backend no lo implementa; solo OAuth Google + anónimo).
- Multi-provider IA extras (OpenAI/Anthropic) — solo agregar clase en `provider_factory.py`.

## Notas de cara a futuras conversaciones

- La identidad primaria es el JWT en `localStorage`; el `ip_hash` es el respaldo server-side.
- No usar proxy de Next hacia el backend en dev: rompería la IP que alimenta el `ip_hash`.
- Al continuar, arrancar desde `Fase 1`; las fases son secuenciales.
- Existe documentación previa del backend: `tech-bot-ia-backend-plan.md` (ejecutado 2026-09-05).