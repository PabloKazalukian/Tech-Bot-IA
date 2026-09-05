# Tech-Bot-IA — Plan del Backend (EnglishDevBot)

> Fecha: 2026-09-04 · Estado: aprobado, pendiente de ejecución
> Fuente: revisión del código existente en `backend/` + decisiones tomadas con el usuario.

> **2026-09-05 · EJECUTADO (verificación end-to-end OK)**
> Toda la verificación de Fases 1–4 pasó exitosa (curl/PS): auth anónima → crear
> conversación → respuesta IA real → 429 al 3er mensaje de la conversación y al
> 5º del día. Quedó pendiente únicamente Google OAuth con credenciales reales.
> Nota: el modelo `llama-3.3-70b-versatile` dejó de estar disponible en la cuenta
> de Groq (404 model_not_found) → se reemplazó por `openai/gpt-oss-120b`.
> Se agregó además: ruta `GET /` amigable y middleware de logs estilo Nest.

## Objetivo

Dejar funcionando el backend FastAPI para que un usuario **practique inglés** vía
IA (temas: inglés + documentación/dev). Guarda usuarios y conversaciones en
PostgreSQL. El usuario puede entrar **sin login** (se le asigna un id anónimo) y
si después se registra, **conserva ese mismo id** y su historial.

## Estado actual del código (revisado)

Ya implementado y razonablemente ordenado:

- FastAPI + SQLAlchemy 2.0 asíncrono + Alembic (estructura limpia en `app/`).
- Modelos: `User`, `Conversation`, `Message` (`app/models/`).
- Auth anónimo con JWT (`POST /auth/anonymous`) + link con Google OAuth.
- Módulo IA multi-proveedor (`app/ai/`) con interfaz `BaseAIProvider`,
  implementación Groq (LangChain) y factory. Fácil agregar OpenAI/Anthropic.
- Pipeline de prompts (`app/core/prompt_controller.py`): sanitiza → valida scope
  → envía historial a la IA → verifica respuesta → persiste.
- Rate limiter (`app/core/rate_limiter.py`): hoy 4 conversaciones/día + 2
  iteraciones por conversación (se va a cambiar, ver Fase 3).
- PostgreSQL 17 local corriendo en el puerto 5432 (servicio `postgresql-x64-17`).

## Decisiones tomadas con el usuario

| Tema | Decisión |
|------|----------|
| Rate limit | **4 mensajes/día totales** + **2 por conversación** |
| Identidad anónima | JWT en localStorage del frontend como identidad primaria + **hash de IP (SHA-256 + salt) como respaldo** para no perder la identidad si se borra la cache |
| Base de datos | **Postgres local 17** existente (credenciales verificadas: `postgres` / `postgres`) |
| Frontend | Hoy es 100% mock (no llama a la API). **Fuera de alcance** de esta pasada; se conecta en una fase posterior |
| Google OAuth | Queda listo como registro opcional, pero **no funciona sin credenciales reales** de Google Cloud Console |

## Fases

### Fase 1 · Entorno de Python (Python 3.13.7 local)

- Crear venv en `backend/.venv` e instalar deps.
- **Ajustar `requirements.txt` para Py 3.13**: `asyncpg==0.29.0` no compila en
  3.13 (faltan wheels) → subir a `asyncpg>=0.30.0`. El resto se prueba durante
  el install (pydantic/FastAPI resuelven a la última 2.x, compatible).
- Crear `backend/.env` (nunca se commitea) con:
  - `DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/techbot_ia`
  - `JWT_SECRET` generado random
  - `GROQ_API_KEY=` → **la pega el usuario** (no escribirla en el chat)
  - `MAX_MESSAGES_PER_DAY=4` (nueva variable)

### Fase 2 · Base de datos

- Crear la DB `techbot_ia` en el Postgres local (vía psql).
- Generar migración inicial (`alembic revision --autogenerate`).
- Aplicar `alembic upgrade head`.
- Verificar tablas: `users`, `conversations`, `messages`.

### Fase 3 · Ajustes de código

1. **Rate limit nuevo (elegido por el usuario)**: 4 mensajes **total/día** + 2
   por conversación.
   - Reemplazar el contador por-día por `User.messages_sent_today` (reset diario
     con `usage_reset_date`, que ya existe).
   - Check en `POST /conversations/{id}/messages` con `SELECT ... FOR UPDATE`
     (row lock) para evitar la carrera de peticiones simultáneas.
   - Incrementa el contador solo si la IA respondió correctamente.
   - Mantener el límite de 2 iteraciones por conversación
     (`Conversation.iterations_used`).
2. **IP-hash como respaldo de identidad**:
   - Nueva columna `User.ip_hash` (SHA-256 de la IP + salt del settings; nunca
     IP cruda).
   - Helper `hash_ip()` en `app/utils/` (o `app/core/`).
   - `POST /auth/anonymous`: si no hay token válido, **reutilizar el usuario por
     `ip_hash` reciente** antes de crear uno nuevo.
   - Actualizar `ip_hash` en cada request autenticado.
3. **Fix bug de OAuth Google**:
   - Hoy `/auth/google/callback` exige header `Authorization: Bearer`, pero el
     redirect del browser no lo manda → 401 fijo.
   - Fix: `GET /auth/google/login?token=<anonimo>` guarda el token en la sesión
     (SessionMiddleware ya existe en `main.py`) y el callback lo recupera,
     vincula la cuenta y **redirige al frontend** con el `access_token` nuevo.
   - Si no hay `GOOGLE_CLIENT_ID` configurado → devolver 501 avisando.
4. **Robustez IA**:
   - Envolver errores del provider → 502 con mensaje amigable.
   - Verificar el parámetro `timeout` de `ChatGroq` en la versión instalada
     (probable causa de TypeError → usar `request_timeout` si es la API vieja).
5. **Cleanups**:
   - `datetime.utcnow` → `datetime.now(timezone.utc)` (deprecado en 3.12/3.13).
   - Alinear `max_length` de `MessageIn` con `MAX_PROMPT_LENGTH`.
   - CORS desde settings (no `allow_origins=["*"]`).

### Fase 4 · Verificación end-to-end

- Levantar uvicorn (`uvicorn app.main:app --reload`).
- Probar con curl el flujo completo:
  1. `POST /auth/anonymous` → obtener JWT.
  2. `POST /conversations` → crear conversación.
  3. `POST /conversations/{id}/messages` → respuesta IA real.
  4. Verificar 429 al 3er mensaje en la misma conversación.
  5. Verificar 429 en el 5º mensaje del día.
- Confirmar que `.env` no se trackea (`git status` limpio).

### Fase 5 · Opcional / documentación

- Actualizar `README.md` del backend (nuevo límite, IP-hash, setup local).
- Google OAuth real (requiere credenciales en Google Cloud Console).

## Fuera de alcance

- Conectar el frontend (hoy es mock; fase futura).
- Google OAuth sin credenciales reales.
- Multi-provider IA adicional (OpenAI/Anthropic): solo hay que agregar la clase
  y registrarla en `provider_factory.py`.

## Notas de cara a futuras conversaciones

- Al continuar, arrancar desde `Fase 1` del plan; las fases son secuenciales.
- La DB de dev es `techbot_ia` en Postgres local (17) con user `postgres`.
- El único secreto que faltará del lado del usuario: `GROQ_API_KEY`.
- Si python de la máquina cambia de 3.13, revisar nuevamente las versiones de
  `asyncpg` y `pydantic`.