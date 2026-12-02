# Plan de Correcciones Backend — Tech Bot IA

Fecha: 2026-12-02  
Autor: Agente de planificación

---

## Resumen de Problemas Detectados

| # | Problema | Severidad | Área |
|---|----------|-----------|------|
| 1 | Faltan índices compuestos en FK calientes | 🔴 Crítica | DB / Performance |
| 2 | Migraciones no probadas; ID inválido en `b2c3d4e5f6g7` | 🔴 Crítica | CI/CD / DB |
| 3 | Crecimiento descontrolado de `users` (logout, sin cookie, huérfanos Google) | 🟠 Alta | DB / Lógica |
| 4 | Fechas naive + `date.today()` usa TZ del servidor | 🟠 Alta | DB / Lógica |
| 5 | Cuota como contador simple en `users` (sin historial) | 🟡 Media | DB / Arquitectura |
| 6 | Datos no guardados: tokens, modelo, provider, `updated_at` | 🟡 Media | DB / Observabilidad |
| 7 | Sin `ondelete` a nivel BD (solo cascade en ORM) | 🟡 Media | DB / Integridad |

---

## 1. Índices Compuestos en Foreign Keys (Crítico)

### Problema
PostgreSQL **no crea índices automáticamente en FK**. Solo existen `ix_users_ip_hash` e `ix_users_device_id`. Las dos queries calientes son:

- `conversations` filtradas por `user_id` ordenadas por `created_at` (listar conversaciones del usuario)
- `messages` filtradas por `conversation_id` ordenadas por `created_at` (cargar historial)

Sin índices compuestos, estos scans son *sequential scans* en tablas que crecerán.

### Solución
Crear migración con índices compuestos:

```sql
-- conversations: user_id + created_at DESC (para listar recientes primero)
CREATE INDEX ix_conversations_user_created ON conversations (user_id, created_at DESC);

-- messages: conversation_id + created_at ASC (para historial cronológico)
CREATE INDEX ix_messages_conversation_created ON messages (conversation_id, created_at ASC);
```

### Archivos a tocar
- Nueva migración Alembic: `alembic/versions/XXXX_add_fk_indexes.py`
- Verificar en `test_conversation_crud.py` y tests de chat que los planes de query usan los índices (`EXPLAIN ANALYZE` en test de integración opcional).

---

## 2. Migraciones No Probadas + ID Inválido (Crítico)

### Problemas
1. **Tests usan `Base.metadata.create_all`** → el esquema de test **nunca** pasa por migraciones. Un *drift* entre modelos y migraciones no se detecta.
2. **Migración `b2c3d4e5f6g7`** tiene revision ID no hexadecimal (`g` no es hex). Alembic lo acepta pero es mala práctica y rompe tooling.

### Solución A: Test de Migraciones (Requerido)
Añadir test que:
1. Levanta Postgres de test (ya existe fixture `postgres_dsn`).
2. Ejecuta **todas las migraciones** con `alembic upgrade head` sobre ese engine.
3. Compara esquema resultante vs `Base.metadata` (usar `sqlalchemy.inspect` o `alembic.command.check`).
4. Falla si hay diferencias (columnas, índices, constraints, tipos).

### Solución B: Corregir ID de Migración
- Renombrar `b2c3d4e5f6g7_add_password_hash.py` → `b2c3d4e5f6a7_add_password_hash.py` (o similar hex válido).
- Actualizar `down_revision` en la migración siguiente (`a1b2c3d4e5f6_add_flagged_count.py`).
- **Cuidado**: si ya hay entornos con esa migración aplicada, requiere `alembic stamp` manual o script de migración de datos. Como es proyecto en desarrollo, regenerar desde cero es aceptable.

### Archivos a tocar
- `tests/test_migrations.py` (nuevo)
- `alembic/versions/b2c3d4e5f6g7_add_password_hash.py` → renombrar y corregir
- `alembic/versions/a1b2c3d4e5f6_add_flagged_count.py` → actualizar `down_revision`
- `conftest.py`: opcional, fixture que corra migraciones en lugar de `create_all` (para tests de integración reales).

---

## 3. Limpieza de Usuarios Huérfanos (Alta)

### Problema
- **Cada logout** → `AuthService.logout()` crea `User` nuevo (línea 200-203).
- **Cada cliente sin cookie** → `create_anonymous_session()` crea `User` nuevo (línea 91-94).
- **Vinculación Google** → si había `current_user` anónimo, se *upgradea* (línea 160-165), pero **el usuario anónimo original queda en la tabla** (no se borra, solo se marca `is_registered=True`). Si el usuario ya tenía cuenta Google, se crea usuario nuevo (línea 167-177) y el anónimo previo queda huérfano.
- No hay job de limpieza (cron, pg_cron, o tarea en background).

### Solución: Estrategia en Capas

#### A. Soft Delete + Job de Limpieza (Recomendado)
1. Añadir columna `deleted_at: Mapped[datetime | None]` en `User` (nullable, indexado).
2. En `logout()`: **no crear usuario nuevo**, solo limpiar cookie y retornar `anonymous_id` nuevo (generado en cliente) o rotar `device_id`. Si se quiere mantener auditoría, marcar `deleted_at = now()` en el usuario viejo.
3. En `google_callback()`: si hay `current_user` anónimo que se upgrada, **marcar `deleted_at` en el original** (o fusionar datos y borrar).
4. Job periódico (APScheduler, pg_cron, o script externo): borrar `users` donde `deleted_at < now() - 30 días` **y** `is_registered = false` **y** `conversations` vacías **y** `messages` vacíos.

#### B. Alternativa: Upsert por `device_id` (Más Limpio)
- `create_anonymous_session`: `INSERT ... ON CONFLICT (device_id) DO UPDATE SET ...` → evita duplicados por dispositivo.
- `logout`: rotar `device_id` (nueva cookie) + opcional `deleted_at` en el viejo.
- Requiere `UNIQUE(device_id)` en `users` (actualmente solo `index=True`, no `unique=True`).

**Recomendación**: Implementar **A** (soft delete + job) por compatibilidad y auditoría. El unique en `device_id` se puede añadir después.

### Archivos a tocar
- `app/models/user.py`: añadir `deleted_at`, índice parcial `WHERE deleted_at IS NULL`.
- `app/services/auth_service.py`: `logout()`, `google_callback()` → soft delete.
- `app/core/cleanup_job.py` (nuevo): job APScheduler o script standalone.
- `app/main.py`: arrancar scheduler en lifespan (si APScheduler).
- Migración: `alembic/versions/XXXX_add_deleted_at.py`.

---

## 4. Fechas: Timestamptz + Día UTC Explícito (Alta)

### Problema
- `created_at`, `usage_reset_date` usan `DateTime` naive (`timezone.utc` pero `.replace(tzinfo=None)`).
- `date.today()` en `rate_limiter.py:11` y `user.py:62` usa **zona horaria del servidor** → reset de cuota inconsistente si servidor no está en UTC.

### Solución
1. **Modelos**: Cambiar `DateTime` → `DateTime(timezone=True)` (SQLAlchemy mapea a `timestamptz`).
   - `User.created_at`, `Conversation.created_at`, `Message.created_at`.
   - `User.usage_reset_date`: cambiar `Date` → `DateTime(timezone=True)` (momento exacto del reset en UTC).
2. **Lógica de reset**: Usar `datetime.now(timezone.utc)` y comparar fecha UTC (`dt.date()`).
3. **Migración**: `ALTER COLUMN ... TYPE timestamptz USING column AT TIME ZONE 'UTC'` (asumiendo que los naive guardados son UTC).
4. **Tests**: Verificar que reset ocurre a medianoche UTC.

### Archivos a tocar
- `app/models/user.py`, `conversation.py`, `message.py`: tipos de columna.
- `app/core/rate_limiter.py`: `_reset_daily_counter_if_needed` → usar UTC.
- `app/models/user.py`: property `messages_remaining_today` → usar UTC.
- Migración: `alembic/versions/XXXX_timestamptz.py`.
- Tests: `test_rate_limits.py` añadir caso de cambio de día UTC.

---

## 5. Tabla de Uso (Usage) para Historial y Planes Pagos (Media)

### Problema
Contador `messages_sent_today` en `users` no deja rastro de: tokens, modelo, proveedor, costo, conversación.

### Solución: Nueva Tabla `message_usage`
```python
class MessageUsage(Base):
    __tablename__ = "message_usage"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    message_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)  # "groq", "openai", etc.
    model: Mapped[str] = mapped_column(String(100), nullable=False)    # "openai/gpt-oss-120b"
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Numeric(10, 6), nullable=False)  # o Integer en micro-USD
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
```
Índices: `(user_id, created_at)`, `(conversation_id, created_at)`.

### Integración
- En `ChatService._persist_and_count()` / `send_message_stream`: tras persistir mensajes, crear fila `MessageUsage` con datos del proveedor.
- `BaseAIProvider` debe devolver `token_usage` (input/output) en `agenerate`/`astream` → extender interfaz.
- Mantener `messages_sent_today` en `User` como **caché denormalizado** para rate limit rápido (evita join).

### Archivos a tocar
- `app/models/usage.py` (nuevo) + `__init__.py` export.
- `app/ai/base_provider.py`: añadir `token_usage` en respuesta (dataclass o tuple).
- `app/ai/groq_provider.py`: extraer usage de respuesta Groq.
- `app/services/chat_service.py`: persistir `MessageUsage`.
- Migración: `alembic/versions/XXXX_add_message_usage.py`.

---

## 6. Datos Faltantes: Tokens, Modelo, Provider, updated_at (Media)

### Problema
- No se guarda `updated_at` en ninguna tabla.
- No se guarda qué modelo/proveedor/tokens usó cada mensaje.

### Solución Parcial (Ver Sección 5 para tokens/modelo/provider)
Añadir `updated_at` en todas las tablas principales:

```python
updated_at: Mapped[datetime] = mapped_column(
    DateTime(timezone=True),
    default=lambda: datetime.now(timezone.utc),
    onupdate=lambda: datetime.now(timezone.utc),
    nullable=False,
)
```
- SQLAlchemy `onupdate` solo funciona en `flush`/`commit` de ORM. Para bulk updates, usar `server_onupdate=func.now()` (PostgreSQL `DEFAULT` + trigger) o manejar en aplicación.

### Archivos a tocar
- `app/models/user.py`, `conversation.py`, `message.py`: añadir `updated_at`.
- Migración: `alembic/versions/XXXX_add_updated_at.py`.

---

## 7. ON DELETE CASCADE a Nivel BD (Media)

### Problema
`cascade="all, delete-orphan"` solo existe en ORM. Si se borra vía SQL directo o otra app, quedan huérfanos.

### Solución
Añadir `ondelete="CASCADE"` en todas las FK:

| Tabla | FK | Acción |
|-------|-----|--------|
| `conversations` | `user_id → users.id` | `CASCADE` |
| `messages` | `conversation_id → conversations.id` | `CASCADE` |
| `message_usage` (nueva) | `user_id → users.id` | `CASCADE` |
| `message_usage` | `conversation_id → conversations.id` | `CASCADE` |
| `message_usage` | `message_id → messages.id` | `CASCADE` |

### Archivos a tocar
- `app/models/conversation.py`: `ForeignKey("users.id", ondelete="CASCADE")`
- `app/models/message.py`: `ForeignKey("conversations.id", ondelete="CASCADE")`
- `app/models/usage.py` (nuevo): FKs con `ondelete="CASCADE"`
- Migración: `alembic/versions/XXXX_add_ondelete_cascade.py` (usar `op.drop_constraint` + `op.create_foreign_key`).

---

## Orden de Ejecución Recomendado

| Fase | Tareas | Dependencias |
|------|--------|--------------|
| **0** | Corregir ID migración `b2c3d4e5f6g7` | Ninguna |
| **1** | Test de migraciones (`test_migrations.py`) | Fase 0 |
| **2** | Índices compuestos FK | Fase 1 (para que test pase) |
| **3** | Timestamptz + UTC day | Independiente |
| **4** | `updated_at` en modelos | Independiente |
| **5** | `ondelete=CASCADE` en FKs | Independiente |
| **6** | Soft delete `deleted_at` + job limpieza | Requiere migración |
| **7** | Tabla `message_usage` + tokens/modelo/provider | Requiere cambios en providers |
| **8** | Integración completa + tests de regresión | Todas las anteriores |

---

## Estimación de Esfuerzo

| Tarea | Complejidad | Riesgo |
|-------|-------------|--------|
| Fix migración ID | Baja | Bajo (solo dev) |
| Test migraciones | Media | Medio (cambia CI) |
| Índices FK | Baja | Bajo |
| Timestamptz | Media | Medio (migración datos) |
| updated_at | Baja | Bajo |
| ON DELETE CASCADE | Media | Medio (migración constraints) |
| Soft delete + job | Media | Medio (lógica auth) |
| Tabla usage + providers | Alta | Alto (cambia interfaz IA) |

---

## Próximos Pasos Inmediatos

1. **Crear issue/PR** con este plan para revisión.
2. **Ejecutar Fase 0-1** (fix ID + test migraciones) — base para todo lo demás.
3. **Ejecutar Fase 2** (índices) — ganancia inmediata de performance.
4. **Planificar Fase 3-5** en sprint siguiente (migraciones de esquema).
5. **Fase 6-7** requieren diseño de job scheduler y extensión de proveedores IA — planificar como features separadas.

---

## Notas de Implementación

- **No tocar** `backend/app/utils/prueba.py` (archivo personal).
- Tests deben seguir usando `httpx.AsyncClient` + `ASGITransport` + `pytest-asyncio`.
- Fixtures de `conftest.py` son la única fuente de verdad para DB de test.
- Para leer contadores reales en tests: usar `session_factory()` (nueva sesión), no fixture `db` (identity map cachea).
- IA en tests: **solo** `fake_provider(FakeProvider(...))` o `FakeProvider(fail=True)`.