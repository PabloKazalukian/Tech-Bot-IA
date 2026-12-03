import logging
import time
from collections.abc import AsyncIterator
from typing import Union

from langchain_core.messages import BaseMessage

from app.ai.base_provider import AIResponse, BaseAIProvider, StreamChunk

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

    Recibe una lista ordenada de proveedores. Si el primero falla, pasa al
    siguiente durante un periodo de cooldown. Despues del cooldown reintenta
    el proveedor original.
    """

    def __init__(self, providers: list[tuple[str, BaseAIProvider]]) -> None:
        if not providers:
            raise ValueError("FallbackProvider requiere al menos un proveedor")
        self._states = [_ProviderState(p, name) for name, p in providers]

    def _pick_provider(self) -> _ProviderState:
        """Devuelve el primer proveedor disponible; si todos estan en cooldown,
        usa el primero de la lista (fallback al primario)."""
        for state in self._states:
            if state.is_available:
                return state
        # Todos en cooldown: usar el primero como ultimo recurso
        return self._states[0]

    async def agenerate(self, messages: list[BaseMessage]) -> AIResponse:
        last_exc: Exception | None = None

        for state in self._states:
            if not state.is_available:
                continue
            try:
                result = await state.provider.agenerate(messages)
                state.mark_healthy()
                # Backward compat: algunos tests esperan string, pero el contrato es AIResponse
                # Devolver AIResponse como dicta el contrato
                return result
            except Exception as exc:
                last_exc = exc
                state.mark_failed()
                logger.warning(
                    "FallbackProvider: agenerate fallo en '%s' (%s), probando siguiente",
                    state.name,
                    exc,
                )

        # Si llegamos aca, todos fallaron o estan en cooldown — intentar con el primero
        first = self._states[0]
        if first.is_available:
            try:
                result = await first.provider.agenerate(messages)
                first.mark_healthy()
                return result
            except Exception as exc:
                last_exc = exc
                first.mark_failed()

        raise last_exc or RuntimeError("FallbackProvider: todos los proveedores fallaron")

    async def astream(self, messages: list[BaseMessage]) -> AsyncIterator[Union[str, StreamChunk]]:
        last_exc: Exception | None = None

        for state in self._states:
            if not state.is_available:
                continue
            try:
                async for chunk in state.provider.astream(messages):
                    yield chunk
                state.mark_healthy()
                return
            except Exception as exc:
                last_exc = exc
                state.mark_failed()
                logger.warning(
                    "FallbackProvider: astream fallo en '%s' (%s), probando siguiente",
                    state.name,
                    exc,
                )

        # Fallback final al primero
        first = self._states[0]
        if first.is_available:
            try:
                async for chunk in first.provider.astream(messages):
                    yield chunk
                first.mark_healthy()
                return
            except Exception as exc:
                last_exc = exc
                first.mark_failed()

        raise last_exc or RuntimeError("FallbackProvider: todos los proveedores fallaron")
