# Limpieza de Código Muerto: `prompt_controller.py` y Unificación de Verificación

> **Fecha:** 2026-12-02  
> **Estado:** Planificado, listo para ejecutar  
> **Origen:** Revisión de problemas detectados tras auditoría de arquitectura (ver conversación anterior)

---

## Problemas Identificados

1. **`process_user_prompt` (líneas 149-195 en `prompt_controller.py`)** — Función **muerta** que duplica el pipeline completo (sanitize → validate → IA → verify → persist). `ChatService` ya maneja ambos flujos (JSON y streaming) con sus propios métodos `_process_user_prompt` y `send_message_stream`.

2. **`_verify_ai_response` duplicado** — Existe en dos lugares con lógica idéntica:
   - `prompt_controller.py:83-90`
   - `chat_service.py:54-64`
   - Debe unificarse en la capa de servicio (`ChatService`), que es dueña de validar respuestas de IA.

3. **Imports huérfanos** — Tras eliminar `process_user_prompt`, varios imports en `prompt_controller.py` quedarán sin uso.

---

## Plan de Acción

### Paso 1: Eliminar `process_user_prompt` de `prompt_controller.py`
- Borrar líneas 149-195 (función completa + docstring)
- Función ya no se importa ni usa en ningún lado (verificado con `grep`)

### Paso 2: Eliminar `_verify_ai_response` de `prompt_controller.py`
- Borrar líneas 83-90
- `ChatService._verify_ai_response` (estático) es la versión canónica

### Paso 3: Limpiar imports huérfanos en `prompt_controller.py`
Revisar y remover imports que ya no se usan tras los borrados:
- `Message`, `MessageRole`, `Conversation`, `User` (de `app.models.*`)
- `ai_concurrency_guard` (de `app.ai.concurrency_guard`)
- Cualquier otro que quede sin uso

> **Nota:** `prepare_user_prompt` **se mantiene** — es usada por `ChatService` para el pipeline compartido (sanitiza + valida + guardrail + historial) en ambos flujos.

### Paso 4: Ejecutar tests y validar
```bash
pytest
```
- Suite completa debe pasar (tests B1–B12)
- El fixture `fake_provider` en `conftest.py` sigue funcionando porque parchea `prompt_controller.get_ai_provider` para el guardrail dentro de `prepare_user_prompt`

---

## Archivos a Modificar

| Archivo | Cambios |
|---------|---------|
| `app/core/prompt_controller.py` | Eliminar `process_user_prompt` (149-195), eliminar `_verify_ai_response` (83-90), limpiar imports |

---

## Criterios de Aceptación

- [ ] `pytest` pasa sin errores (verde completo)
- [ ] No hay referencias rotas a `process_user_prompt` ni `_verify_ai_response` de `prompt_controller`
- [ ] `ChatService` sigue usando su propio `_verify_ai_response` y `_persist_and_count`
- [ ] `prepare_user_prompt` sigue exportada y funcional para el guardrail

---

## Riesgo: **Bajo**
- Cambios son solo **eliminación de código muerto** y consolidación de lógica duplicada
- No se toca lógica de negocio activa
- Tests cubren ambos flujos (JSON y streaming) con `FakeProvider`