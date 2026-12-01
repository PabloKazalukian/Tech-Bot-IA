# Tech-Bot-IA

Asistente de inglés técnico para desarrolladores: backend **FastAPI** (Python) +
frontend **Next.js** (React 19). Soporta conversación para practicar inglés
técnico y resumen/traducción de documentación.

## Estructura

- `backend/` — API FastAPI: SQLAlchemy async + Postgres, JWT propio, límites de
  uso (4 mensajes/día, 2 turnos por conversación), multi-provider de IA
  (hoy Groq). Detalle y setup en [backend/README.md](backend/README.md).
- `frontend/` — App Next.js 16 (App Router) + React 19. Chat con streaming SSE,
  contextos (`useChat`, `useUser`), UI con shadcn/ui.
- `documents/` — Documentación y planes.

## Documentación

- [documents/TESTING.md](documents/TESTING.md) — cómo funcionan y cómo correr los tests.
- [documents/plans/tech-bot-ia-testing-plan.md](documents/plans/tech-bot-ia-testing-plan.md) — plan de testing (fases A–D, estado ✅ A/B/C).
- [documents/plans/tech-bot-ia-chat-conversaciones-integration-plan.md](documents/plans/tech-bot-ia-chat-conversaciones-integration-plan.md) — plan de integración conversaciones + chat.

## Tests

| Suite | Comando | Estado | Requisito |
| --- | --- | --- | --- |
| Backend | `cd backend && pytest` | 57 passed | Docker Desktop arriba (Postgres desechable vía testcontainers) |
| Frontend | `cd frontend && npm run test && npx tsc --noEmit` | 21 passed | — |

Ambas suites corren **offline**: sin red a Groq, contra bases/aplicaciones
desechables, sin tocar datos reales. Detalle completo en
[documents/TESTING.md](documents/TESTING.md).