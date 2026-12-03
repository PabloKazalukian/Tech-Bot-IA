import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Union

import httpx
from langchain_core.messages import BaseMessage

from app.ai.base_provider import AIResponse, BaseAIProvider, StreamChunk
from app.observability import metrics

logger = logging.getLogger(__name__)


def _extract_content(result) -> str:
    """Extrae el contenido de string de un resultado de proveedor.

    Acepta tanto AIResponse (nuevo contrato) como string (compatibilidad).
    """
    if isinstance(result, AIResponse):
        return result.content
    return str(result)


# Tiempo de cooldown (en segundos) antes de reintentar un proveedor que fallo.
_COOLDOWN_SECONDS = 60.0


def _is_retryable_error(exc: Exception) -> bool:
    """Determina si un error debe activar el cooldown del circuit breaker.

    Solo errores transitorios del proveedor (rate limit, server errors, timeouts)
    activan cooldown. Errores de cliente (400, 401, 403) NO activan cooldown.
    """
    # Timeouts y errores de conexión
    if isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException, httpx.ConnectError)):
        return True

    # HTTP status codes via response attribute (httpx, aiohttp, etc.)
    if hasattr(exc, "response") and exc.response is not None:
        status = getattr(exc.response, "status_code", None)
        if status is not None:
            return status == 429 or 500 <= status < 600

    # Groq/LangChain exceptions con status_code directo
    if hasattr(exc, "status_code"):
        status = exc.status_code
        return status == 429 or 500 <= status < 600

    # Otros errores de red/conexión comunes
    if isinstance(exc, (ConnectionError, OSError)):
        return True

    return False


class _ProviderState:
    """Estado interno de un proveedor dentro del circuit breaker."""

    def __init__(self, provider: BaseAIProvider, name: str) -> None:
        self.provider = provider
        self.name = name
        self._cooldown_until: float = 0.0

    @property
    def is_available(self) -> bool:
        return time.monotonic() >= self._cooldown_until

    def mark_failed(self) -> None:
        self._cooldown_until = time.monotonic() + _COOLDOWN_SECONDS
        logger.warning(
            "FallbackProvider: proveedor '%s' marcado en cooldown hasta %.1f",
            self.name,
            self._cooldown_until,
        )

    def mark_healthy(self) -> None:
        if self._cooldown_until > 0:
            logger.info("FallbackProvider: proveedor '%s' recuperado del cooldown", self.name)
        self._cooldown_until = 0.0


class FallbackProvider(BaseAIProvider):
    """Proveedor que implementa patron circuit breaker.

    Recibe una lista ordenada de proveedores. Si el primero falla con error
    reintentable, pasa al siguiente durante un periodo de cooldown. Despues
    del cooldown reintenta el proveedor original.
    """

    def __init__(self, providers: list[tuple[str, BaseAIProvider]]) -> None:
        if not providers:
            raise ValueError("FallbackProvider requiere al menos un proveedor")
        self._states = [_ProviderState(p, name) for name, p in providers]

    async def agenerate(self, messages: list[BaseMessage]) -> AIResponse:
        last_exc: Exception | None = None

        for state in self._states:
            if not state.is_available:
                continue
            started = time.perf_counter()
            try:
                result = await state.provider.agenerate(messages)
                state.mark_healthy()
                metrics.ai_provider_requests_total.inc(
                    provider=state.name, operation="generate", status="success"
                )
                metrics.ai_provider_duration_seconds.observe(
                    time.perf_counter() - started,
                    provider=state.name,
                    operation="generate",
                )
                return result
            except Exception as exc:
                last_exc = exc
                metrics.ai_provider_requests_total.inc(
                    provider=state.name, operation="generate", status="error"
                )
                metrics.ai_provider_duration_seconds.observe(
                    time.perf_counter() - started,
                    provider=state.name,
                    operation="generate",
                )
                if _is_retryable_error(exc):
                    state.mark_failed()
                    logger.warning(
                        "FallbackProvider: agenerate fallo en '%s' (%s), probando siguiente",
                        state.name,
                        exc,
                    )
                else:
                    # Error no reintentable (ej. 400): no hacer fallback, propagar
                    logger.warning(
                        "FallbackProvider: agenerate error no reintentable en '%s' (%s)",
                        state.name,
                        exc,
                    )
                    raise

        raise last_exc or RuntimeError("FallbackProvider: todos los proveedores fallaron")

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[Union[str, StreamChunk]]:
        last_exc: Exception | None = None

        for state in self._states:
            if not state.is_available:
                continue

            # Flag clave: una vez emitido el primer token al cliente NO se puede
            # hacer fallback (el cliente ya vio contenido y no se puede "rebobinar").
            emitted_first_chunk = False
            started = time.perf_counter()

            try:
                async for chunk in state.provider.astream(messages):
                    has_content = (
                        isinstance(chunk, StreamChunk) and bool(chunk.content)
                    ) or (isinstance(chunk, str) and bool(chunk))

                    if not emitted_first_chunk:
                        if has_content:
                            emitted_first_chunk = True
                            metrics.ai_stream_chunks_total.inc(provider=state.name)
                            yield chunk
                    else:
                        if has_content:
                            metrics.ai_stream_chunks_total.inc(provider=state.name)
                        yield chunk

                # Completó sin error: marcar healthy y terminar
                state.mark_healthy()
                metrics.ai_provider_requests_total.inc(
                    provider=state.name, operation="stream", status="success"
                )
                metrics.ai_provider_duration_seconds.observe(
                    time.perf_counter() - started,
                    provider=state.name,
                    operation="stream",
                )
                return

            except Exception as exc:
                last_exc = exc
                metrics.ai_provider_requests_total.inc(
                    provider=state.name, operation="stream", status="error"
                )
                metrics.ai_provider_duration_seconds.observe(
                    time.perf_counter() - started,
                    provider=state.name,
                    operation="stream",
                )

                if emitted_first_chunk:
                    # Ya emitimos tokens al cliente: NO hacer fallback, propagar error
                    logger.warning(
                        "FallbackProvider: astream fallo en '%s' DESPUÉS de emitir tokens (%s) — sin fallback",
                        state.name,
                        exc,
                    )
                    raise

                # Fallo ANTES de emitir primer token: intentar siguiente proveedor si es reintentable
                if _is_retryable_error(exc):
                    state.mark_failed()
                    logger.warning(
                        "FallbackProvider: astream fallo en '%s' antes de emitir (%s), probando siguiente",
                        state.name,
                        exc,
                    )
                    continue  # Probar siguiente proveedor

                # Error no reintentable: propagar sin fallback
                logger.warning(
                    "FallbackProvider: astream error no reintentable en '%s' (%s)",
                    state.name,
                    exc,
                )
                raise

        raise last_exc or RuntimeError("FallbackProvider: todos los proveedores fallaron")