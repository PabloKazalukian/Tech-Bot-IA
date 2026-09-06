# Frontend — instrucciones para agentes

Aplicación Next.js 16 (App Router) + React 19 + TypeScript + Tailwind/shadcn-ui.
Trabajo e idioma de los mensajes: **español**.

## Comandos

- Correr los tests: `npm run test` (alias de `vitest run`).
- Un archivo: `npx vitest run tests/api.test.ts`.
- Typecheck: `npx tsc --noEmit`.
- Verificación de una tarea que toca código: `npm run test` **y** `npx tsc --noEmit`, ambos verdes.

## Estructura (no existe `src/`)

- `app/` — rutas/páginas de Next.
- `components/` — UI. `components/chat-messages.tsx`, `components/chat-input.tsx`, `components/ui/` (shadcn).
- `context/` — `chat-context.tsx` (ChatProvider/useChat: mensajes, streaming, fallback JSON, retry, contadores), `user-context.tsx` (useUser).
- `lib/` — `api.ts` (fetch + parser SSE `streamChatMessage`, `ApiError`), `utils.ts` (`cn`).
- `tests/` — suite vitest (jsdom + Testing Library).

## Reglas y convenciones

- Alias `@` → raíz de `frontend/` (configurado en `tsconfig.json` y `vitest.config.ts`): importar `@/context/chat-context`, `@/lib/api`, etc.
- **No hay i18n**: los strings de la UI están hardcodeados en español.
- Componentes interactivos llevan `"use client"`.
- Los tests viven en `frontend/tests/**` y **corren offline**: mockear los bordes (`fetch`, `useChat`/`useUser`, `@/lib/api`) en vez de hacer HTTP real.
- Para mockear `@/lib/api` usar `importOriginal` (los tests dependen de la clase real `ApiError` para el `instanceof` del catch). El parser SSE se testea con `vi.stubGlobal("fetch", ...)` devolviendo un `Response` con `ReadableStream`.
- El token de sesión se lee de `localStorage["techbot_access_token"]` (limpiar en `beforeEach`).
- Antes de escribir un test de componente, **leer el componente real**: hay strings exactos (placeholders, hints, avisos) y comportamientos que pican si se asumen:
  - `replaceTurn` usa el `assistantMessage` final del resultado, no los tokens parciales del bubble de typing.
  - Tras un fallo el mensaje del usuario se conserva; solo el bubble de typing pasa a burbuja de error (`isError`) con botón **Reintentar**.
  - react-markdown (sin `remark-gfm`) no renderiza tablas como tabla.
- Config de tests: `vitest.config.ts` (jsdom, setup `tests/setup.ts`, alias `@`); `tests/setup.ts` agrega jest-dom, `cleanup()` y shim de `scrollIntoView`.

Documentación completa de los tests: `documents/TESTING.md`. Lineamientos por fase: `documents/plans/tech-bot-ia-testing-plan.md`.