# EnglishDevBot — Backend

Backend en **FastAPI** con un bot de IA para documentacion y traduccion del ingles:

1. Practicar inglés (conversación y corrección de gramática).
2. Resumir documentación técnica en inglés (frameworks, lenguajes, cloud, etc).

## Arquitectura

```
app/
├── main.py                 # entrypoint FastAPI
├── config.py                # settings (.env)
├── database.py               # engine async + sesión SQLAlchemy
├── models/                  # ORM (SQLAlchemy 2.0): User, Conversation, Message
├── schemas/                  # Pydantic (I/O de la API)
├── auth/
│   ├── jwt_handler.py         # emisión/verificación de JWT propio
│   ├── google_oauth.py        # Login con Google vía Authlib
│   └── dependencies.py        # get_current_user (Depends)
├── ai/
│   ├── base_provider.py       # interfaz común (multi-provider)
│   ├── groq_provider.py       # implementación con LangChain + Groq
│   └── provider_factory.py    # selecciona el provider por config (hoy: groq)
├── core/
│   ├── prompt_controller.py   # pipeline: sanitiza -> valida -> IA -> verifica -> guarda
│   └── rate_limiter.py        # límites de uso
└── routers/                  # endpoints HTTP
```

### Sobre "Passport"

Passport.js es una librería propia del ecosistema Node.js — no existe en Python.
El equivalente estándar en FastAPI es **Authlib** (cliente OAuth2/OIDC) combinado
con **python-jose** para emitir nuestros propios JWT. Eso es lo que implementa
`app/auth/`.

### Flujo de usuario (anónimo → Google)

1. El frontend llama `POST /auth/anonymous` sin token → se crea un `User` con un
   `anonymous_id` (UUID) y se devuelve un JWT propio.
2. El frontend guarda ese JWT (ej. localStorage) y lo manda en cada request
   (`Authorization: Bearer <token>`).
3. Si el usuario decide loguearse con Google, se llama `GET /auth/google/login`
   **mandando el JWT anónimo actual**. Al volver del callback, esa MISMA fila de
   `User` se actualiza con `email`, `google_id` y `is_registered=True` — por lo
   que conserva todo su historial de conversaciones.

### Pipeline del prompt controller (`core/prompt_controller.py`)

1. **Sanitiza**: quita HTML/scripts, recorta longitud, neutraliza patrones de
   prompt injection conocidos (`utils/sanitizer.py`).
2. **Valida scope**: rechaza mensajes vacíos, demasiado largos o con intentos
   de jailbreak evidentes. El _system prompt_ enviado a la IA es la segunda
   barrera (le indica explícitamente mantenerse en el tema).
3. **Envía a la IA**: arma el historial completo como mensajes LangChain
   (`SystemMessage` + `HumanMessage`/`AIMessage`) y llama al provider activo.
4. **Verifica** la respuesta (no vacía, formato correcto).
5. **Guarda** ambos mensajes (usuario + IA) y devuelve el resultado.

### Multi-provider

`ai/base_provider.py` define el contrato (`agenerate`). Hoy solo existe
`GroqProvider`, pero agregar OpenAI/Anthropic es sumar una clase nueva +
registrarla en `provider_factory.py`, sin tocar el resto del sistema.

### Límites de uso (`core/rate_limiter.py`)

- **4 mensajes por día en total** por usuario (contador que resetea a
  medianoche, guardado en `User.messages_sent_today` / `usage_reset_date`).
- **2 iteraciones (pares prompt/respuesta) por conversación**
  (`Conversation.iterations_used`). Al llegar al límite, hay que crear una
  conversación nueva.

### Identidad anónima

- El JWT es la identidad primaria (frontend lo guarda en localStorage).
- Como **respaldo**, cada usuario guarda el hash SHA-256 de su IP + salt
  (`User.ip_hash`, nunca la IP cruda). Si el frontend pierde el token,
  `POST /auth/anonymous` recupera el usuario anónimo más reciente de esa IP
  en lugar de crear uno nuevo (`app/core/ip_hash.py`).

## Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# completar DATABASE_URL, JWT_SECRET, GOOGLE_CLIENT_ID/SECRET, GROQ_API_KEY

# crear tablas (primera vez)
alembic revision --autogenerate -m "init"
alembic upgrade head

uvicorn app.main:app --reload
```

## Endpoints principales

| Método | Ruta                           | Descripción                             |
| ------ | ------------------------------ | --------------------------------------- |
| POST   | `/auth/anonymous`              | Crea/recupera sesión anónima (JWT)      |
| GET    | `/auth/google/login`           | Inicia login con Google                 |
| GET    | `/auth/google/callback`        | Callback de Google, vincula la cuenta   |
| GET    | `/auth/me`                     | Datos del usuario actual                |
| GET    | `/conversations`               | Lista el historial de conversaciones    |
| POST   | `/conversations`               | Crea una conversación nueva             |
| GET    | `/conversations/{id}/messages` | Mensajes de una conversación            |
| POST   | `/conversations/{id}/messages` | Envía un mensaje (pasa por el pipeline) |

## Tests

Suite `pytest` (**57 casos**, B1–B12 + auth E2E + auth manual/device/cookies +
guardrails + fallback) que corre la app real in-process
(`httpx.AsyncClient` + `ASGITransport`) contra un **Postgres desechable**
(testcontainers) y un **proveedor de IA fake** — sin red a Groq y sin tocar la
base de desarrollo.

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

pytest            # los 57 (requiere Docker Desktop arriba)
```

Detalle de fixtures, casos y gotchas: [documents/TESTING.md](../documents/TESTING.md).

## Notas de producción

- `Postgres en la nube`: cualquier proveedor sirve (Supabase, Neon, RDS) siempre
  que soporte conexión async (`postgresql+asyncpg://...`).
- Restringir `allow_origins` de CORS en `main.py` al dominio real del frontend.
- Rotar `JWT_SECRET` y no commitear `.env`.
- Considerar mover el rate-limit de "conversaciones por día" a Redis si el
  proyecto escala a múltiples instancias (ahora mismo vive en la fila del
  usuario en Postgres, lo cual es correcto para un solo backend).
