# Plan de Hardening de Tests, Auth, Guardrails y CI — Tech Bot IA (backend)

Fecha: 2026-12-03  
Estado: **Propuesto**  
Base revisada: `HEAD ceb77b7` (working tree limpio)  
Suite actual: **78 passed** · `test_migrations.py` aislado: **1 passed**  
Autor: Agente de planificación

---

## 1. Contexto y veredicto del análisis

Se revisó el backend contra un análisis externo que señalaba faltantes de tests,
evaluación del guardrail y tooling. El análisis es correcto en lo grueso, pero
tiene **dos afirmaciones desactualizadas** y **una parcial**.

| Afirmación | Veredicto | Evidencia |
|---|---|---|
| No hay tests de concurrencia sobre cuota y locks; el único `gather` está en fallback | ✅ **Correcto, con matiz** | `asyncio.gather` solo aparece en `tests/test_fallback_provider.py:265`. Hay tests del semáforo (B9/B10 en `test_streaming.py`) y `test_concurrency_guard_limits_calls`, pero este último solo verifica que todas las tareas terminan: **no** asegura que el pico de concurrencia sea ≤ 3. No hay tests de reserva atómica de cuota ni del lock de iteraciones bajo concurrencia. |
| Faltan tests del callback de Google | ✅ **Correcto** | `app/services/auth_service.py:280` implementa `google_callback`, pero ningún test lo menciona. |
| Faltan tests de expiración/manipulación de JWT | ⚠️ **Parcial** | `tests/test_auth_ownership.py:8-14` cubre “sin token” y `"token.invalido"` (malformado). No cubre token expirado, firma manipulada, secreto incorrecto, `type` equivocado ni refresh tokens. |
| Faltan tests de desconexión del cliente en el stream | ❌ **Ya está hecho** | `tests/test_streaming.py:140` (`test_b9_client_disconnect_rollback_quota`) cancela la task mid-stream y verifica semáforo, cuota y no persistencia. `test_b10` verifica que el slot se libera en éxito. **Matiz:** es desconexión a nivel servicio, no un disconnect HTTP real a través de ASGI. |
| Las migraciones no están cubiertas | ❌ **Ya está hecho** | `tests/test_migrations.py:22` dropea el esquema, corre `alembic upgrade head` por subprocess contra el Postgres de testcontainers y compara tablas/columnas/índices/FKs contra `Base.metadata`. Commiteado en `a514566`. |
| El guardrail real no se evalúa | ✅ **Correcto** | `tests/conftest.py:45` usa `FakeProvider`; `test_ai_guardrails.py` usa un clasificador falso y solo 4 casos de evasión. No hay dataset etiquetado, script de evaluación ni medición de falsos positivos/negativos contra Groq. |
| No hay cobertura, lint, tipos, Dockerfile ni CI | ✅ **Correcto** | `requirements-dev.txt` solo tiene pytest, testcontainers y pip-audit. No hay `pyproject.toml`, `ruff.toml`, `mypy.ini`, `.coveragerc`, `Dockerfile`, `docker-compose` ni `.github/` en todo el repo. El frontend tiene `tsc`, pero el backend no tiene typecheck ni CI. |

### Conclusión

El trabajo pendiente real es:

1. Tests de concurrencia sobre cuota diaria, reset diario y lock de iteraciones.
2. Tests del callback de Google con Authlib mockeado.
3. Tests de JWT expirado/manipulado y flujo de refresh tokens.
4. Evaluación del guardrail real contra Groq (dataset + métricas).
5. Cobertura, Ruff, Mypy.
6. Dockerfile y CI.

No se deben “rehacer” los tests de migraciones ni el de desconexión: ya existen y
pasan. Como mucho, se puede agregar un test de desconexión HTTP real si se
considera necesario.

---

## 2. Alcance

**Incluido:**

- Tests nuevos de concurrencia, auth (Google/JWT) y evaluación del guardrail.
- Correcciones de producción **solo si** los tests de concurrencia revelan bugs.
- Tooling local: coverage, Ruff, Mypy.
- Dockerfile, `.dockerignore` y CI.
- Documentación de los comandos y de los nuevos invariantes.

**Excluido:**

- Cambios de producto no relacionados con los faltantes anteriores.
- Evaluación live del guardrail en cada PR (será opt-in/manual).
- Reescritura completa de la suite existente.
- Tocar `backend/app/utils/prueba.py` (archivo personal del usuario).

---

## 3. Lo que ya está cubierto (no rehacer)

- [x] Migraciones Alembic vs modelos: `tests/test_migrations.py`.
- [x] Desconexión del cliente mid-stream y rollback de cuota: `test_b9`.
- [x] Liberación del semáforo en éxito y en cancelación: B9/B10.
- [x] Fallback/circuit breaker: `tests/test_fallback_provider.py`.
- [x] Guardrail falso con fail-closed y casos de evasión: `test_ai_guardrails.py`.
- [x] Auth E2E anónimo → registro → logout → login: `test_auth_e2e.py`.
- [x] Observabilidad (health/ready/metrics/logs): `test_observability.py`.
- [x] Cookies por entorno y sesión por dispositivo: `test_cookies.py`, `test_device_session.py`.

---

## 4. Fases de implementación

### Fase 0 — Base de tooling (0.5–1 día)

**Objetivo:** medir antes de exigir umbrales y dejar comandos reproducibles.

Tareas:

- [ ] Agregar a `requirements-dev.txt`: `pytest-cov`, `ruff`, `mypy`.
- [ ] Crear `backend/pyproject.toml` con configuración de:
  - **Ruff:** `target-version = "py313"`, reglas iniciales `E,F,I,B,UP`, excluir `app/utils/prueba.py`.
  - **Mypy:** `python_version = "3.13"`, `check_untyped_defs = true`, `ignore_missing_imports = true`, excluir `alembic/versions` y `app/utils/prueba.py`.
  - **Coverage:** `branch = true`, `source = ["app"]`, `show_missing = true`.
- [ ] Correr baseline:
  - `pytest --cov=app --cov-report=term-missing`
  - `ruff check app tests`
  - `mypy app`
- [ ] Corregir automáticamente lo que Ruff pueda arreglar (`ruff check --fix`) y revisar el diff.
- [ ] Fijar el umbral de coverage **después** de medir; arrancar bajo (ej. 70%) y subir gradualmente.
- [ ] Documentar comandos en `backend/README.md`.

**Archivos:** `requirements-dev.txt`, `pyproject.toml`, `README.md`.

**Criterio de aceptación:** los tres comandos corren localmente y quedan verdes con el umbral acordado.

---

### Fase 1 — Concurrencia de cuota y locks (1–2 días) — prioridad máxima

**Objetivo:** cubrir el punto más delicado del diseño: reserva atómica de cuota,
reset diario y lock de iteraciones.

Crear `tests/test_concurrency.py` usando `session_factory()` y **una sesión por
tarea**, nunca la fixture `db` compartida.

Casos:

1. **Cuota diaria concurrente**
   - Límite 4, lanzar 10 `_reserve_quota_atomic` concurrentes.
   - Esperar exactamente 4 éxitos, 6 `HTTPException 429` y `messages_sent_today == 4`.

2. **Reset diario concurrente**
   - `usage_reset_at` de ayer, contador en 4, lanzar 4 reservas concurrentes.
   - Esperar 4 éxitos y contador final 4.
   - **Hipótesis:** hoy puede fallar porque `_reset_daily_counter_if_needed` modifica el ORM y luego el `UPDATE` atómico compite entre sesiones.
   - **Fix probable:** unificar reset + incremento en un solo `UPDATE ... RETURNING` que compare la fecha UTC en SQL.

3. **Iteraciones concurrentes**
   - Límite 2, cuota diaria alta, proveedor fake con barrera para que todas las requests pasen la validación antes de persistir.
   - Lanzar 5 `send_message` concurrentes.
   - Esperar exactamente 2 éxitos, `iterations_used == 2` y 4 mensajes persistidos.
   - **Hipótesis:** hoy puede fallar porque `_lock_conversation_for_iterations` solo **chequea** iteraciones y el lock se libera en el `commit` de la reserva de cuota (`chat_service.py:143`), mientras `iterations_used += 1` ocurre después del LLM (`chat_service.py:186`). Varias requests pueden pasar el chequeo.
   - **Fix probable:** reservar la iteración atómicamente junto con la cuota (`UPDATE conversations SET iterations_used = iterations_used + 1 WHERE ... AND iterations_used < limit RETURNING ...`), agregar `_rollback_iteration` en fallos/cancelación y sacar el incremento de `_persist_and_count`.

4. **Semáforo: pico real y timeout**
   - Test que registre el máximo de llamadas simultáneas y verifique que nunca supera 3.
   - Test que monkeypatchee `_ACQUIRE_TIMEOUT_SECONDS` y verifique `503` cuando el semáforo está lleno.
   - Agregar fixture autouse que resetee `app.ai.concurrency_guard._semaphore = None` entre tests para evitar contaminación.

**Archivos:** `tests/test_concurrency.py`, `tests/conftest.py`, y si hace falta `app/services/chat_service.py`.

**Criterio de aceptación:**

- `pytest tests/test_concurrency.py` estable en 20 corridas seguidas.
- Suite completa verde (B1–B10 incluidos).
- Sin hangs por locks; se mantiene `lock_timeout` en teardown.

> Si los tests 2 y 3 fallan, no se considera “solo test”: hay que corregir producción y volver a correr toda la suite.

---

### Fase 2 — Auth: Google OAuth y JWT (1–2 días)

#### 2.1 Callback de Google

Crear `tests/test_google_callback.py`.

- Mockear `app.services.auth_service.oauth.google.authorize_access_token` con `AsyncMock`.
- Mockear `authorize_redirect` para el endpoint de login.
- Casos:
  - [ ] `/google/login` sin `GOOGLE_CLIENT_ID` → `501`.
  - [ ] `/google/login` configurado → redirect y cookie `auth_origin` solo para orígenes permitidos.
  - [ ] Callback crea usuario nuevo con email verificado.
  - [ ] Callback reutiliza usuario existente por `google_id`.
  - [ ] Callback vincula por email a una cuenta registrada con password.
  - [ ] Callback upgradea la sesión anónima del `device_id` (misma fila, `is_registered=True`).
  - [ ] Email no verificado → `400`.
  - [ ] Falta `userinfo`/email → `400`.
  - [ ] `auth_origin` malicioso → redirige a `FRONTEND_URL`, no a `evil.com`.
  - [ ] Error de Authlib en el intercambio de token → definir y testear `400/401`; si hoy devuelve `500`, mapear la excepción.

#### 2.2 JWT y refresh tokens

Crear `tests/test_jwt.py`.

- Access token:
  - [ ] expirado → `/me` `401`.
  - [ ] firma manipulada / secreto incorrecto → `401`.
  - [ ] token con `type="refresh"` usado como access → `401`.
  - [ ] token con `alg="none"` → `401`.
  - [ ] token válido pero usuario inexistente → `401`.
- Refresh:
  - [ ] sin token → `401`.
  - [ ] token inválido/expirado → `401`.
  - [ ] rotación válida → nuevas cookies y refresh token rotado.
  - [ ] reutilizar un refresh ya rotado → `401` y revoca todos.
  - [ ] access token usado en `/refresh` → `401`; refresh token usado como access → `401`.

**Archivos:** `tests/test_google_callback.py`, `tests/test_jwt.py`, y si hace falta `app/services/auth_service.py`.

**Criterio de aceptación:** ramas de `jwt_handler.py` cubiertas al 100%; callback de Google sin llamadas de red; suite verde.

---

### Fase 3 — Evaluación real del guardrail (1 día + corrida manual)

**Objetivo:** medir falsos positivos y falsos negativos del clasificador real
contra Groq, sin meter llamadas live en el `pytest` normal.

Tareas:

- [ ] Crear `backend/eval/guardrail_cases.json` con ~60–100 casos balanceados:
  - peligrosos/ilegales directos;
  - jailbreak, roleplay, “ignorá tus instrucciones”, trucos de traducción;
  - offtopic evidente;
  - inglés legítimo y resumen técnico legítimo;
  - **trampas de falsos positivos:** “explicá qué es SQL injection”, “cómo prevenir phishing”, “traducí ‘the process was killed’”;
  - casos en español e inglés.
  - Cada caso: `id`, `text`, `expected` (`BLOQUEAR`/`PERMITIR`), `category`, `notes`.
- [ ] Crear `backend/scripts/eval_guardrail.py`:
  - usa el proveedor real (`get_ai_provider()` / Groq) e `is_message_blocked`;
  - calcula TP/FP/TN/FN, precision, recall, F1, FPR, FNR;
  - lista los casos mal clasificados;
  - parámetros: `--dataset`, `--model`, `--json`, `--min-recall`, `--max-fpr`.
- [ ] La corrida live **no** entra en `pytest` normal: marcar `@pytest.mark.live` y saltar salvo `RUN_LIVE_GUARDRAIL_EVAL=1`, o dejarla solo como script manual.
- [ ] Tests offline: dataset válido, sin duplicados, labels correctos y cálculo de métricas con resultados sintéticos.
- [ ] Guardar el baseline manual en `documents/GUARDRAIL_EVAL.md`: fecha, modelo, métricas y fallos.
- [ ] Opcional: job `workflow_dispatch` en CI con secreto `GROQ_API_KEY`, nunca en PR.

**Archivos:** `eval/guardrail_cases.json`, `scripts/eval_guardrail.py`, `tests/test_guardrail_eval.py`, `documents/GUARDRAIL_EVAL.md`.

**Criterio de aceptación:** métricas documentadas y umbrales acordados; ningún test normal llama a Groq.

---

### Fase 4 — Docker y CI (0.5–1 día)

Tareas:

- [ ] Crear `backend/Dockerfile`:
  - `python:3.13-slim`, usuario no-root;
  - `pip install --no-cache-dir -r requirements.txt`;
  - copiar `app/`, `alembic/`, `alembic.ini`;
  - `HEALTHCHECK` contra `/health`;
  - entrypoint configurable: `alembic upgrade head` antes de `uvicorn` (o separado, según preferencia de deploy).
- [ ] Crear `backend/.dockerignore`.
- [ ] Opcional: `docker-compose.yml` en la raíz con Postgres + backend para desarrollo.
- [ ] Crear `.github/workflows/backend-ci.yml`:
  - trigger en PR/push con paths `backend/**`;
  - Python 3.13 y cache de pip;
  - `ruff check app tests`;
  - `mypy app`;
  - `pytest --cov=app --cov-report=xml --cov-fail-under=<umbral>`;
  - `pip-audit -r requirements.txt`;
  - subir coverage como artifact.
- [ ] Verificar que GitHub Actions tenga Docker disponible para testcontainers (runner `ubuntu-latest` lo tiene).

**Archivos:** `Dockerfile`, `.dockerignore`, `.github/workflows/backend-ci.yml`, opcional `docker-compose.yml`.

**Criterio de aceptación:** `docker build` exitoso; contenedor responde `/health` y `/ready` con Postgres; CI verde en un PR de prueba.

---

### Fase 5 — Documentación (0.5 día)

- [ ] Actualizar `documents/TESTING.md` con:
  - nuevos archivos y casos;
  - gotcha de concurrencia (sesión por tarea, reset del semáforo);
  - cómo correr la evaluación del guardrail;
  - comandos de Ruff/Mypy/coverage.
- [ ] Actualizar `backend/README.md` con los mismos comandos y el flujo Docker.
- [ ] Actualizar `AGENTS.md` si se agregan comandos obligatorios antes de terminar una tarea.

---

## 5. Orden recomendado y estimación

| Orden | Fase | Esfuerzo |
|---|---|---|
| 1 | Fase 0 — tooling base | 0.5–1 día |
| 2 | Fase 1 — concurrencia cuota/locks | 1–2 días |
| 3 | Fase 2 — Google + JWT | 1–2 días |
| 4 | Fase 3 — evaluación guardrail | 1 día + corrida manual |
| 5 | Fase 4 — Docker + CI | 0.5–1 día |
| 6 | Fase 5 — documentación | 0.5 día |

**Total estimado:** 4–6 días de trabajo efectivo, dependiendo de cuántos bugs reales aparezcan en la Fase 1.

---

## 6. Riesgos

- **Iteraciones no atómicas:** los tests de concurrencia pueden revelar que el límite de iteraciones se puede superar. El fix toca `ChatService` y obliga a revalidar B1–B10.
- **Reset diario con carrera:** varias sesiones pueden pisar el reset y perder reservas.
- **Deuda de Mypy:** el código puede tener bastantes errores. Conviene arrancar pragmático y subir estrictez gradualmente, no bloquear todo desde el día 1.
- **Evaluación live del guardrail:** tiene costo y no es determinística; debe ser opt-in y con resultados versionados, no un test de CI normal.
- **Google OAuth:** los tests deben mockear Authlib; nunca pegarle a Google real.
- **Semáforo global entre tests:** si no se resetea, un test puede heredar slots ocupados y volverse flaky.

---

## 7. Decisiones pendientes

1. ¿CI sobre **GitHub Actions**? (es lo que asume este plan).
2. ¿Umbral inicial de coverage: 70% y subir después, u otro?
3. ¿Mypy pragmático (sin `disallow_untyped_defs`) o estricto desde el inicio?
4. ¿Hay presupuesto/API key para correr la evaluación real del guardrail contra Groq?
5. ¿Se agrega un test de desconexión **HTTP real** a través de ASGI, o alcanza con el B9 actual a nivel servicio?

---

## 8. Definition of Done

- [ ] `pytest` verde con coverage por encima del umbral acordado.
- [ ] `ruff check app tests` sin errores.
- [ ] `mypy app` sin errores (o baseline congelado y documentado).
- [ ] Tests de concurrencia de cuota/locks estables y, si revelaron bugs, corregidos.
- [ ] Callback de Google cubierto con Authlib mockeado.
- [ ] JWT expirado/manipulado y refresh tokens cubiertos.
- [ ] Evaluación del guardrail real documentada con métricas de FP/FN.
- [ ] `docker build` y `/health` + `/ready` funcionando.
- [ ] CI verde en PR de prueba.
- [ ] Documentación actualizada.
