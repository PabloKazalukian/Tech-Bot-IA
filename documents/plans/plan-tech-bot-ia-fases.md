# Plan de implementación — Tech-Bot-IA (features 1, 2, 3, 4)

## Contexto para quien retome este plan

Repo: https://github.com/PabloKazalukian/Tech-Bot-IA
Backend: FastAPI async (SQLAlchemy 2.0 + Postgres), JWT propio, LangChain multi-provider (Groq).
Frontend: Next.js 16 / React 19, chat con streaming SSE.

Este documento define 4 fases independientes. **Ejecutar en orden**, una fase por sesión de trabajo. Al terminar cada fase, marcar el checklist de "Criterios de aceptación" antes de pasar a la siguiente. No mezclar cambios de distintas fases en el mismo commit/PR.

Estado del proyecto al momento de escribir este plan:

- Identidad anónima resuelta por hash de IP (`app/core/ip_hash.py`), usada como clave primaria de reconocimiento — esto se reemplaza en la Fase 1.
- JWT viaja en `localStorage` (frontend) y como query param en el flujo de Google OAuth (`linkGoogle` en `frontend/lib/api.ts`, `auth_router.py`) — se corrige en la Fase 1.
- Rate limiting existe solo a nivel usuario (`messages_sent_today`) y conversación (`iterations_used`), ambos en `app/core/rate_limiter.py` — falta la capa global, se agrega en Fase 3.
- Un solo proveedor de IA activo (Groq), patrón `BaseAIProvider` ya definido en `app/ai/base_provider.py` — listo para extender con fallback en Fase 3.
- Sanitización básica en `app/utils/sanitizer.py` (bleach + regex de inyección) — se refuerza en Fase 4.
- Respuestas de la IA se muestran como texto plano en el frontend — se mejora en Fase 6a (nombrada así para mantener consistencia con la numeración de la conversación original).

---

## Fase 1 — Identificación por dispositivo + corrección del flujo de sesión

**Objetivo:** reemplazar el IP hash como mecanismo de identidad por una cookie de dispositivo persistente, y sacar el JWT de la URL/localStorage.

### Cambios de backend

- `app/auth/jwt_handler.py`: sin cambios de lógica, pero el token que genera ahora se entrega vía cookie, no en el body de la respuesta expuesto al JS.
- `app/routers/auth_router.py`:
  - `/auth/anonymous`: en vez de devolver el token en el JSON, setearlo como cookie `httpOnly`, `Secure`, `SameSite=Lax`, expiración larga (ej. 1 año). Mantener el JSON de respuesta solo con datos no sensibles (`anonymous_id`).
  - `/auth/google/callback`: en vez de redirigir con `?access_token=...` en la URL, setear la cookie ahí también y redirigir sin el token en query string.
  - `/auth/logout` (nuevo endpoint): invalida la cookie actual y crea una sesión anónima nueva (no revive la anónima previa a ese login). Ver la lógica de "Escenario B" más abajo.
- `app/core/ip_hash.py`: dejar de usarse como clave de reconocimiento de usuario. Puede conservarse solo como señal secundaria de abuso (ej. detectar muchas cuentas anónimas nuevas desde la misma IP en poco tiempo), pero no debe determinar qué cuenta se devuelve.
- `app/auth/dependencies.py`: leer el JWT de la cookie en vez de (o además de) `Authorization: Bearer`.

### Lógica de sesión a implementar (clave del punto 2 de la conversación)

1. Login con cuenta de Google que **ya existe** (vinculada a otro `google_id` distinto de la sesión anónima actual): la sesión de este dispositivo pasa a apuntar a esa cuenta existente. La cuenta anónima previa de este dispositivo queda huérfana (no se borra, no importa).
2. Logout: **no** restaurar la cuenta anónima previa al login. Generar una sesión anónima nueva (fila `User` nueva) para este dispositivo. Documentar explícitamente en el código que esto es una decisión de diseño conocida (previene complejidad de "fusión de cuentas", acepta como costo menor que alguien resetee su trial deslogueando).
3. Como mitigación de ese costo: el límite de mensajes para `TRIAL` (anónimo) debe ser bajo (revisar valor actual y considerar bajarlo), reservando los límites generosos para cuentas `REGISTERED`.

### Cambios de frontend

- `frontend/lib/api.ts`: sacar el manejo manual de `localStorage` para el token (`getToken`/`storeToken`/`clearToken`). Los requests deben ir con `credentials: "include"` para que la cookie viaje sola.
- `frontend/context/user-context.tsx`: eliminar el "login mock" (`MOCK_NAME_KEY`, `MOCK_EMAIL_KEY`, la función `login` que solo guarda un nombre en localStorage). Si se quiere mantener un modo demo sin backend, aislarlo detrás de una variable de entorno explícita (ej. `NEXT_PUBLIC_MOCK_AUTH`), nunca como fallback silencioso.
- `linkGoogle()`: ya no necesita pasar el token por query param, porque la cookie ya identifica la sesión en el request al backend.

### Criterios de aceptación

- [ ] El JWT no aparece en ninguna URL (ni en logs de red del browser, ni en `window.location`).
- [ ] El JWT no está en `localStorage` (verificar en devtools → Application → Local Storage).
- [ ] Cerrar y volver a abrir el navegador mantiene la misma cuenta anónima (cookie persistente).
- [ ] Hacer logout y volver a entrar genera una cuenta anónima nueva, no la anterior.
- [ ] Loguear con una cuenta de Google ya existente desde un dispositivo con otra sesión anónima activa no rompe ni fusiona datos incorrectamente.
- [ ] Tests existentes (`test_auth_ownership.py`) siguen pasando; agregar un test nuevo para el flujo de logout.

---

## Fase 2 — Rate limiting global + fallback de proveedor

**Objetivo:** proteger la clave de Groq de saturación por concurrencia, y no depender de un único proveedor.

### Rate limiting en capas

- Ya existen: por usuario (`rate_limiter.py::check_message_limits`) y por conversación (`iterations_used`). No tocar esa lógica.
- Agregar capa **global**: un `asyncio.Semaphore` (valor inicial sugerido: 3, ajustar según límites reales de la cuenta de Groq) que envuelva cualquier llamada a un proveedor de IA. Vivir en un módulo nuevo, ej. `app/ai/concurrency_guard.py`.
- Si el semáforo está lleno y el request espera más de un timeout corto (ej. 5-8 segundos), devolver un 503 explícito ("servidor con alta demanda, reintentá en unos segundos"), no dejar al usuario esperando indefinidamente.
- No usar Redis en esta fase (una sola instancia del backend no lo necesita); dejar comentado en el código dónde se agregaría el día que haya múltiples instancias.

### Fallback de proveedor (patrón circuit breaker)

- Nuevo módulo `app/ai/fallback_provider.py`, implementando `BaseAIProvider`, que recibe una lista ordenada de proveedores.
- Al fallar un proveedor (excepción o respuesta de error), marcarlo con un cooldown temporal (ej. 60 segundos) antes de reintentarlo, y pasar al siguiente proveedor de la lista durante ese cooldown.
- `app/ai/provider_factory.py`: en vez de devolver un único proveedor fijo, devolver una instancia de `FallbackProvider` construida con la lista de proveedores configurados (por ahora puede ser solo Groq con dos API keys distintas, o Groq + un segundo proveedor si ya está disponible).
- Loggear cada vez que se activa un fallback (qué proveedor falló, a cuál se cambió) — esto es la evidencia que después sirve para justificar la decisión de arquitectura en una entrevista.

### Criterios de aceptación

- [x] Simular 5+ requests concurrentes y confirmar que el semáforo limita las llamadas simultáneas a Groq (verificar con logs).
- [x] Simular un fallo del proveedor principal (ej. mockear una excepción) y confirmar que el sistema pasa al proveedor de fallback sin que el usuario vea un error.
- [x] Confirmar que después del cooldown, el proveedor principal vuelve a intentarse.
- [x] Nuevo test: `test_fallback_provider.py` cubriendo al menos el caso "proveedor principal falla → fallback responde".

---

## Fase 3 — Guardrails de seguridad de la IA

**Objetivo:** reducir el riesgo de que el modelo responda a pedidos peligrosos o fuera de scope, más allá de la heurística actual por palabras clave.

### Cambios

- `app/core/prompt_controller.py::_SYSTEM_PROMPTS`: reforzar el texto de ambos system prompts con una instrucción explícita de rechazo a pedidos peligrosos o fuera de scope, sin importar cómo se enmascare el pedido (roleplay, "ignorá tus reglas", traducciones, etc.).
- Nuevo chequeo previo (antes de generar la respuesta completa): una llamada corta y barata al mismo modelo pidiéndole clasificar el mensaje del usuario como dentro/fuera de scope y peligroso/no peligroso, respondiendo en un formato mínimo (ej. `SI`/`NO`). Si clasifica como peligroso, cortar ahí sin gastar tokens en la respuesta completa.
- `app/utils/sanitizer.py`: mantener la heurística de `_OFFTOPIC_BLOCK_TERMS` como primera línea barata, mencionando explícitamente en el comentario que es evadible y que el chequeo real es el paso anterior.
- Agregar un campo `flagged_count` (o similar) al modelo `User`, incrementado cada vez que un mensaje es bloqueado por el guardrail. No banear automáticamente; solo dejar la data disponible para revisión manual futura.

### Criterios de aceptación

- [x] Probar manualmente pedidos peligrosos directos y con distintos intentos de evasión (roleplay, otro idioma, "ignorá tus instrucciones") y confirmar que son rechazados.
- [x] Confirmar que el rechazo no consume una iteración de la conversación ni un mensaje del límite diario (el usuario no debería "gastar cuota" por un intento bloqueado).
- [x] Nuevo test: `test_ai_guardrails.py` con al menos 3 casos de intento de evasión.

### Decisiones de diseño tomadas en Fase 3 (documentadas para quien retome)

- El clasificador responde `BLOQUEAR`/`PERMITIR` (no `SI`/`NO` como ejemplo del plan): más explícito y menos ambiguo para el modelo.
- Si el clasificador falla (provider caído o timeout), se deja pasar el mensaje (fail-open) y se loggea: la negativa queda en manos del system prompt reforzado. Preferimos un falso negativo antes que un bloqueo incorrecto de un mensaje legítimo.
- `flagged_count` se incrementa ante bloqueos del clasificador Y de la heurística barata (`_validate_scope`), ya que ambos cortan el mensaje sin respuesta de IA.
- El bloqueo se persiste con un `commit` temprano dentro `prepare_user_prompt` porque es un caso terminal del request: libera los row locks (ya no se necesita proteger nada) antes de devolver el 400 / evento SSE de error.
- El clasificador reutiliza el mismo `get_ai_provider` (patcheable en tests) y pasa por el concurrency guard como cualquier otra llamada a la IA.

---

## Fase 4 — Formato de respuesta en el frontend

**Objetivo:** que las respuestas de la IA se vean estructuradas (negrita, títulos, listas) en vez de texto plano, sin renderizar HTML crudo del modelo.

### Cambios de backend

- `app/core/prompt_controller.py::_SYSTEM_PROMPTS`: instruir a ambos prompts para que la IA responda en **Markdown** (negrita para correcciones o puntos clave, títulos cortos cuando ordene una explicación en partes, listas cuando compare opciones). Explícitamente prohibir HTML en la respuesta.

### Cambios de frontend

- Agregar `react-markdown` + `rehype-sanitize` como dependencias.
- En el componente que renderiza cada mensaje del asistente (revisar `frontend/context/chat-context.tsx` y el componente de mensaje correspondiente), reemplazar el render de texto plano por `<ReactMarkdown rehypePlugins={[rehypeSanitize]}>{content}</ReactMarkdown>`.
- Confirmar que el streaming SSE sigue funcionando bien con Markdown parcial (un fragmento de streaming puede cortar en medio de una sintaxis Markdown, ej. `**palabra` sin cerrar) — verificar visualmente que no rompe el render mientras llega texto token a token; si genera parpadeos raros, considerar renderizar como texto plano mientras se recibe el stream y aplicar Markdown solo al mensaje final ya completo.

### Criterios de aceptación

- [x] Las respuestas del bot muestran negrita, títulos y listas correctamente en la UI.
- [x] Ningún HTML crudo devuelto por el modelo se inserta directamente en el DOM sin pasar por el sanitizador.
- [x] El streaming en vivo no se ve roto o con artefactos visuales por Markdown incompleto.

### Decisiones de diseño tomadas en Fase 4 (documentadas para quien retome)

- `react-markdown` ya estaba instalado y con los renderers de estilo definidos; solo hacía falta el sanitizador. Se agregó `rehype-sanitize` y se pasó como `rehypePlugins`.
- El streaming ya resuelve el Markdown parcial: la burbuja en vivo (`isTyping`) renderiza texto plano con `whitespace-pre-wrap` y solo se aplica Markdown al mensaje final ya completo. No se tocó esa lógica.
- `rehypeRaw` NO se usa: las etiquetas HTML crudas del modelo se eliminan (no se insertan en el DOM). Un test lo verifica (script/img ausentes del DOM).

---

## Notas para quien retome este plan más adelante

- No adelantar trabajo de fases futuras (voz, documentos, planes de pago) — quedan fuera de este documento a propósito, son features separadas para otra sesión de planificación.
- Si al implementar una fase surge una decisión de diseño no cubierta acá, documentarla en este mismo archivo antes de seguir, para no perder el criterio usado.
