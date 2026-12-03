# Plan de Mejoras de Escalabilidad - Tech Bot IA Backend

> **Nota (2026-12-03):** el `RequestLoggingMiddleware` de
> `app/logging_middleware.py` fue reemplazado por el middleware ASGI puro de
> `app/observability/middleware.py` (mide el stream completo). Ver
> `resilience-fixes-plan.md` para el estado actual.

**Fecha:** 2026-12-03  
**Estado:** ✅ FASE 1 y FASE 2 Completadas  
**Tests:** 58/58 pasando (al momento de este plan; estado actual: 78 passed)

---

## Contexto del Problema

El análisis original identificó 6 cuellos de botella críticos:

1. **Pool de DB sin configurar** - Defaults `pool_size=5, max_overflow=10` agotan conexiones con ~15 streams simultáneos
2. **Transacciones largas + Row Locks** - `SELECT ... FOR UPDATE` en conversation + user antes de LLM; transacción abierta durante toda la generación (~90s con reintentos)
3. **Falta `max_tokens` en Groq** - Sin techo de costo/latencia
4. **Proxy Headers no configurados** - Detrás de Nginx/Render, `request.client.host` = IP del proxy
5. **Historial completo en cada request** - Carga todos los mensajes; límite actual de 2 turnos lo acota pero no escala
6. **Streaming simulado, no real** - Usa `agenerate()` y simula chunks; no aprovecha streaming nativo

---

## FASE 1 - Críticos de Escalabilidad (Completada ✅)

### 1.1 Pool de DB Configurado
**Archivo:** `app/database.py`
```python
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=(settings.ENV == "development"),
    pool_pre_ping=True,
    pool_size=20,           # ← nuevo
    max_overflow=30,        # ← nuevo
    pool_timeout=30,        # ← nuevo
)
```

### 1.2 Reserva Atómica de Cuota + Transacciones Separadas
**Archivo:** `app/services/chat_service.py`

**Nuevo Flujo:**
```
1. Lock conversation (solo iteraciones) → check iteraciones
2. UPDATE users SET messages_sent_today = messages_sent_today + 1 
   WHERE id = ? AND messages_sent_today < limit RETURNING id  ← ATÓMICO
   COMMIT inmediato → conexión libre, locks liberados
3. LLM SIN transacción (sin locks, conexión libre)
4. Si LLM OK → Tx NUEVA: persistir mensajes + usage + iteraciones
5. Si LLM FALLA → Tx NUEVA: ROLLBACK cuota (UPDATE ... -1)
```

**Métodos Clave:**
- `_lock_conversation_for_iterations()` - Solo lock conversation
- `validate_and_reserve_quota()` - Validación previa para streaming (devuelve 404/429 ANTES del stream)
- `_reserve_quota_atomic()` - UPDATE atómico + commit + recarga user fresco
- `_rollback_quota()` - Revierte cuota en tx nueva

### 1.3 max_tokens en Groq
**Archivos:** `app/config.py` + `app/ai/groq_provider.py`
```python
# config.py
GROQ_MAX_TOKENS: int = Field(default=4096, description="Max tokens per Groq response")

# groq_provider.py
max_tokens=settings.GROQ_MAX_TOKENS,
```

### 1.4 Proxy Headers
**Archivo:** `app/main.py`
```python
app = FastAPI(
    ...,
    proxy_headers=True,
    forwarded_allow_ips="*",
)
```

**Archivo:** `app/logging_middleware.py` - Usa `get_client_ip()` que lee `X-Forwarded-For` / `X-Real-IP`

### 1.5 Tests Actualizados
- `tests/test_rate_limits.py` - Mensajes de error actualizados al nuevo formato

---

## FASE 2 - Streaming Real + Preparación Futura (Completada ✅)

### 2.1 Contrato Streaming con Usage
**Archivo:** `app/ai/base_provider.py`
```python
@dataclass
class StreamChunk:
    content: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    is_final: bool = False

async def astream(self, messages) -> AsyncIterator[Union[str, StreamChunk]]:
    # Default: usa agenerate + yield final chunk con usage
```

### 2.2 Groq Streaming Real
**Archivo:** `app/ai/groq_provider.py`
```python
def __init__(self):
    self._llm = ChatGroq(
        ...,
        streaming=True,  # ← Habilita streaming nativo
    )

async def astream(self, messages) -> AsyncIterator[StreamChunk]:
    async for chunk in self._llm.astream(messages):
        yield StreamChunk(content=chunk.content, is_final=False)
        # Último chunk trae response_metadata con token_usage
    yield StreamChunk(
        content="",
        input_tokens=usage.prompt_tokens,
        output_tokens=usage.completion_tokens,
        cost_usd=calculated_cost,
        is_final=True,
    )
```

### 2.3 FallbackProvider Compatible
**Archivo:** `app/ai/fallback_provider.py` - Propaga `StreamChunk` correctamente entre proveedores

### 2.4 Chat Service - Streaming Real
**Archivo:** `app/services/chat_service.py`
- `send_message_stream()` usa `provider.astream()` real token a token
- Acumula contenido, extrae usage del último `StreamChunk`
- Fallback a `agenerate()` si streaming no devuelve usage
- Persistencia con tokens reales al final

### 2.5 Historial por Ventana de Tokens
**Archivo:** `app/core/prompt_controller.py`
```python
async def _load_history_window(
    conversation, db, max_tokens=4000, model_name="gpt-3.5-turbo"
) -> list:
    # Carga mensajes desde el más reciente hacia atrás
    # Usa tiktoken para conteo preciso
    # Fallback: ~4 chars = 1 token
    # System prompt siempre incluido
```

### 2.6 Dependencias
**Archivo:** `requirements.txt`
```
tiktoken==0.8.0
```

### 2.7 Tests Actualizados
- `tests/conftest.py` - `FakeProvider.astream` yield `StreamChunk` final
- `tests/test_fallback_provider.py` - Tests adaptados a `AIResponse` vs string

---

## Resultados de Tests

```
=========================== 58 passed, 1 warning in 30s =======================
```

Todos los tests existentes pasan sin modificaciones de lógica de negocio.

---

## Archivos Modificados

### FASE 1
| Archivo | Tipo |
|---------|------|
| `app/database.py` | Config pool |
| `app/config.py` | `GROQ_MAX_TOKENS` |
| `app/ai/groq_provider.py` | `max_tokens` |
| `app/main.py` | `proxy_headers` |
| `app/logging_middleware.py` | IP real |
| `app/services/chat_service.py` | Refactor mayor: reserva atómica, tx separadas |
| `app/routers/chat_router.py` | Validación previa streaming |
| `app/core/rate_limiter.py` | Import `_reset_daily_counter_if_needed` |
| `tests/test_rate_limits.py` | Mensajes error |

### FASE 2
| Archivo | Tipo |
|---------|------|
| `app/ai/base_provider.py` | `StreamChunk`, contrato `astream` |
| `app/ai/groq_provider.py` | Streaming real nativo |
| `app/ai/fallback_provider.py` | Compatibilidad `StreamChunk` |
| `app/services/chat_service.py` | Streaming real en `send_message_stream` |
| `app/core/prompt_controller.py` | `_load_history_window()` |
| `requirements.txt` | `tiktoken` |
| `tests/conftest.py` | `FakeProvider` actualizado |
| `tests/test_fallback_provider.py` | Tests a `AIResponse` |

---

## Próximos Pasos Opcionales (FASE 3+)

| Mejora | Descripción |
|--------|-------------|
| **Rate limit por IP real** | Usar `X-Forwarded-For` en `AuthRateLimiter` |
| **Historial por tokens en producción** | Cambiar `prepare_user_prompt` a usar `_load_history_window` cuando se aumente límite de turnos |
| **Redis para concurrency guard** | Semaforo distribuido multi-instancia |
| **Métricas/Observabilidad** | Prometheus + Grafana para pool, latencia, errores |
| **Cache de embeddings** | Para guardrail si se vuelve costoso |

---

## Decisiones de Diseño Clave

1. **UPDATE ... RETURNING atómico** vs Row Lock prolongado: Elimina race condition sin bloquear DB durante LLM
2. **Commit entre reserva y LLM**: Conexión devuelta al pool inmediatamente; escalabilidad horizontal real
3. **StreamChunk con `is_final`**: Contrato extensible; proveedores sin usage en streaming devuelven chunk final vacío con usage=None
4. **Fallback a `agenerate`**: Si streaming no da usage, una llamada extra obtiene métricas completas
5. **tiktoken opcional con fallback**: No rompe si no está instalado; estimación razonable

---

## Cómo Verificar en Desarrollo

```bash
# 1. Verificar pool en logs
uvicorn app.main:app --reload
# Logs deberían mostrar conexiones reutilizadas

# 2. Test concurrencia manual
for i in {1..20}; do curl -X POST ... & done; wait
# No deberían aparecer timeouts de pool

# 3. Verificar streaming real
curl -N -X POST .../stream
# Tokens llegan progresivamente, no en bloque final

# 4. Verificar headers proxy
# Detrás de nginx: logs muestran IP real, no 127.0.0.1
```