import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import TypeVar

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Limite global de llamadas concurrentes al proveedor de IA.
# Ajustar segun los limites reales de la cuenta de Groq (u otro proveedor).
_MAX_CONCURRENT_AI_CALLS = 3

# Timeout maximo que un request puede esperar para adquirir el semaforo.
# Si se supera, devolvemos 503 en vez de bloquear al usuario.
_ACQUIRE_TIMEOUT_SECONDS = 7.0

# Semaforo global — se crea una vez en el arranque del proceso.
# NOTA: esto protege una sola instancia del backend.
# Para multiples instancias habria que usar Redis (u otro store distribuido)
# con un pattern similar a redlock; lo dejamos documentado aqui.
_semaphore: asyncio.Semaphore | None = None


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(_MAX_CONCURRENT_AI_CALLS)
    return _semaphore


async def acquire_ai_slot() -> None:
    """Adquiere un slot del semaforo global. Lanza 503 si el timeout se excede."""
    sem = _get_semaphore()
    try:
        await asyncio.wait_for(sem.acquire(), timeout=_ACQUIRE_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        logger.warning(
            "Concurrency guard: timeout al adquirir slot "
            "(semaphore lleno, %d slots en uso)", _MAX_CONCURRENT_AI_CALLS
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "El servidor esta con alta demanda. "
                "Reintenta en unos segundos."
            ),
        ) from None


def release_ai_slot() -> None:
    """Libera un slot del semaforo global."""
    sem = _get_semaphore()
    sem.release()


async def ai_concurrency_guard(func: Callable[..., Coroutine[T, None, T]], *args, **kwargs) -> T:
    """Wrapper que ejecuta `func` dentro del semaforo global.

    Uso:
        result = await ai_concurrency_guard(provider.agenerate, history)
    """
    await acquire_ai_slot()
    try:
        return await func(*args, **kwargs)
    finally:
        release_ai_slot()
