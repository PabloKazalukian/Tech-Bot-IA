# Plan de Resiliencia — Tech Bot IA (backend)

Fecha: 2026-12-03  
Estado: **Completado (Fases 1, 2 y 3)** · `pytest`: **78 passed**  
Autor: Agente de planificación

---

## Resumen de Problemas y Estado

| # | Problema | Severidad | Estado | Archivo principal |
|---|----------|-----------|--------|-------------------|
| 1 | Circuit breaker no se usaba en producción (factory devolvía el crudo si la cadena tenía 1) | 🔴 Alta | ✅ Corregido | `app/ai/provider_factory.py` |
| 2 | Fallback en streaming concatenaba respuestas si el primario fallaba a mitad | 🔴 Alta | ✅ Corregido | `app/ai/fallback_provider.py` |
| 3 | Cualquier excepción activaba cooldown de 60 s (incluso un 400) | 🔴 Alta | ✅ Corregido | `app/ai/fallback_provider.py` |
| 4 | Código muerto: bloque final inalcanzable + `_pick_provider` sin uso | 🟡 Media | ✅ Eliminado | `app/ai/fallback_provider.py` |
| 5 | Desconexión del cliente SSE: parcial perdido + cuota devuelta | 🟡 Media | ✅ Definido (Opción A) | `app/services/chat_service.py` |
| 6 | `RequestLoggingMiddleware` usaba `BaseHTTPMiddleware` (mal con streams; medía solo headers) | 🟡 Media | ✅ Reemplazado (ASGI puro) | `app/observability/middleware.py` |
| 7 | Faltaba request-id, logs estructurados, métricas y health/readiness con DB | 🟡 Media | ✅ Implementado | `app/observability/*`, `app/main.py` |

---

## Fase 1 — Core Fixes (circuit breaker / fallback / cooldown)

### 1. Circuit breaker activo en producción
`get_ai_provider()` ahora **siempre** devuelve `FallbackProvider(chain)`, aunque
la cadena tenga un solo proveedor. El cooldown/reintento se ejecuta de verdad en
prod (antes solo en tests, que inyectaban `FallbackProvider` a mano).

```python
@lru_cache
def get_ai_provider() -> BaseAIProvider:
    chain = _build_provider_chain()
    return FallbackProvider(chain)
```

### 2. Fallback en streaming sin concatenar
`FallbackProvider.astream` marca `emitted_first_chunk`:
- Falla **antes** del primer token → si es reintentable, prueba el siguiente.
- Falla **después** del primer token → **no** hace fallback, propaga el error
  (el cliente ya vio contenido; no se puede “rebobinar”).

### 3. Cooldown selectivo (`_is_retryable_error`)
Solo activan cooldown los errores transitorios:
- `429`
- `5xx`
- timeouts (`asyncio.TimeoutError`, `httpx.TimeoutException`)
- errores de conexión (`httpx.ConnectError`, `ConnectionError`/`OSError`)

Un `400`/`401`/`403` (error de cliente/config) **no** penaliza al proveedor para
todos los usuarios.

### 4. Código muerto eliminado
- Se quitó `_pick_provider()` (sin uso).
- Se quitaron los bloques finales de reintento inalcanzables en `agenerate` y
  `astream` (el `for` ya recorre todos los estados).

### Tests
`tests/test_fallback_provider.py` (14): fallback antes/después del primer token,
cooldown solo en 429/5xx/timeout, sin cooldown en 400/401, recuperación tras
cooldown, ausencia de código muerto. `FakeProvider` ahora acepta `fail_status` y
`fail_exception`.

---

## Fase 2 — SSE Robustez (semáforo + desconexión)

### 5. Desconexión del cliente y liberación del semáforo
- Se corrigió un **leak crítico**: el slot de `concurrency_guard` se libera en
  `finally` con el flag `slot_acquired` (una sola vez, éxito/error/cancelación).
  Si `acquire_ai_slot()` falla con 503, no se libera de más.
- `asyncio.CancelledError` (desconexión) se maneja aparte: se devuelve la cuota,
  se loguea con la cantidad de tokens emitidos y se re-lanza.
- **Decisión (Opción A)**: no se persiste la respuesta parcial. El usuario puede
  reintentar sin costo.

```python
slot_acquired = False
try:
    await acquire_ai_slot(); slot_acquired = True
    ...
except asyncio.CancelledError:
    ... rollback cuota ...; raise
except Exception:
    ... rollback cuota ...; yield error; return
finally:
    if slot_acquired:
        release_ai_slot()
```

### Tests
`tests/test_streaming.py` (B5–B10):
- **B9**: cancelación mid-stream → semáforo liberado, cuota devuelta, sin
  persistencia.
- **B10**: stream exitoso → slot liberado (regresión del leak).

---

## Fase 3 — Observabilidad

### 6. Middleware ASGI puro
`app/observability/middleware.py` reemplaza a `BaseHTTPMiddleware`:
- Intercepta `send` y loguea/metrica en `http.response.body` con
  `more_body=False` → **duración real del stream SSE completo**.
- Genera/propaga `X-Request-ID` (header entrante o UUID nuevo) y lo setea en un
  `contextvar` para todos los logs del request.
- Cubre desconexiones/errores en `finally`.

### 7. Observabilidad completa
Nuevo paquete `app/observability/`:

| Archivo | Responsabilidad |
|---------|-----------------|
| `context.py` | request-id por request (`contextvars`). |
| `logging_config.py` | `JsonFormatter` (prod) / `PlainFormatter` (dev), con `request_id`; configuración idempotente. |
| `metrics.py` | Registry compatible con Prometheus (counter/gauge/histogram, texto `0.0.4`). |
| `middleware.py` | Middleware ASGI puro (request-id + duración + métricas). |

Endpoints en `app/main.py`:

| Endpoint | Propósito | Comportamiento |
|----------|-----------|----------------|
| `GET /health` | Liveness | `200 {"status":"ok"}` sin tocar la DB. |
| `GET /ready` | Readiness | `SELECT 1`; `200` si la DB responde, `503` si no. |
| `GET /metrics` | Scrape Prometheus | `text/plain; version=0.0.4` con métricas HTTP + IA. |

Métricas de IA instrumentadas en `FallbackProvider`:
`ai_provider_requests_total`, `ai_provider_duration_seconds`,
`ai_stream_chunks_total`.

### Decisión: sin dependencias nuevas
El plan original proponía `prometheus-fastapi-instrumentator` y
`python-json-logger`, pero **no estaban instalados** y agregarlos rompía el
entorno/tests. Se implementaron equivalentes con la stdlib (mismo formato de
exposición Prometheus y JSON estructurado). `requirements.txt` **no cambió**.
Si se prefiere las librerías estándar, el swap es directo.

### Tests
`tests/test_observability.py` (11): `/health` sin DB, `/ready` 200/503,
`X-Request-ID` generado/propagado/único, log `http_request` con `duration_ms` y
`request_id`, `JsonFormatter` válido, `/metrics` con counters/histogramas/gauge,
y que la duración del log de un stream lento (100 ms) supere 80 ms.

---

## Verificación final

```sh
cd backend
pytest
# 78 passed
```

Desglose por archivo:

| Archivo | Tests |
|---------|-------|
| `test_ai_guardrails.py` | 13 |
| `test_auth_e2e.py` | 3 |
| `test_auth_ownership.py` | 2 |
| `test_conversation_crud.py` | 1 |
| `test_cookies.py` | 8 |
| `test_device_session.py` | 5 |
| `test_fallback_provider.py` | 14 |
| `test_migrations.py` | 1 |
| `test_observability.py` | 11 |
| `test_rate_limits.py` | 4 |
| `test_register_login.py` | 7 |
| `test_sanitization.py` | 3 |
| `test_streaming.py` | 6 |
| **Total** | **78** |

---

## Criterios de aceptación

- [x] `get_ai_provider()` siempre devuelve `FallbackProvider` (circuit breaker activo).
- [x] Streaming: sin fallback tras el primer token; con fallback si falla antes.
- [x] Cooldown solo por 429, 5xx y timeouts; 400/401 no lo activan.
- [x] Código muerto eliminado (`_pick_provider`, bloques inalcanzables).
- [x] Desconexión mid-stream → libera semáforo, devuelve cuota, sin persistir parcial.
- [x] Middleware ASGI mide la duración real del SSE.
- [x] `X-Request-ID` en header de respuesta y en logs del request.
- [x] Logs estructurados JSON en producción (plain en dev), con request-id.
- [x] `/health` (liveness) y `/ready` (readiness con DB) funcionando.
- [x] `/metrics` expone counters/histogramas/gauge.
- [x] `pytest` verde (78 passed).
