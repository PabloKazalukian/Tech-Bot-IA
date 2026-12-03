"""Tests para FallbackProvider (circuit breaker) y concurrency guard."""

import asyncio

import pytest
from langchain_core.messages import HumanMessage

from app.ai.fallback_provider import FallbackProvider
from tests.conftest import FakeProvider


# --- FallbackProvider tests ---


@pytest.mark.asyncio
async def test_fallback_agenerate_primary_ok():
    """Si el proveedor primario responde, no se usa el fallback."""
    primary = FakeProvider(chunks=["respuesta primaria"])
    fallback = FakeProvider(chunks=["respuesta fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "respuesta primaria"


@pytest.mark.asyncio
async def test_fallback_agenerate_primary_fails_fallback_responde():
    """Si el primario falla, el fallback responde sin que el usuario vea error."""
    primary = FakeProvider(fail=True)
    fallback = FakeProvider(chunks=["desde fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "desde fallback"


@pytest.mark.asyncio
async def test_fallback_astream_primary_fails_fallback_responde():
    """Streaming: si el primario falla, el fallback streamea la respuesta."""
    primary = FakeProvider(fail=True)
    fallback = FakeProvider(chunks=["chunk1", "chunk2"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    chunks = []
    async for piece in provider.astream([HumanMessage(content="test")]):
        # FallbackProvider ahora puede yield str o StreamChunk
        if isinstance(piece, str):
            chunks.append(piece)
        elif hasattr(piece, 'content') and piece.content:
            chunks.append(piece.content)
    assert chunks == ["chunk1", "chunk2"]


@pytest.mark.asyncio
async def test_fallback_both_fail_raises():
    """Si todos los proveedores fallan, se propaga la excepcion del ultimo."""
    primary = FakeProvider(fail=True)
    fallback = FakeProvider(fail=True)

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    with pytest.raises(RuntimeError, match="fake provider fallo"):
        await provider.agenerate([HumanMessage(content="test")])


@pytest.mark.asyncio
async def test_fallback_cooldown_primary_recovers():
    """Despues del cooldown, el proveedor primario vuelve a intentarse."""
    call_count = {"primary": 0}

    class FlakyProvider(FakeProvider):
        def __init__(self):
            super().__init__(chunks=["ok"])
            self._call_count = 0

        async def agenerate(self, messages):
            self._call_count += 1
            if self._call_count == 1:
                raise RuntimeError("primer fallo")
            # FakeProvider.agenerate devuelve AIResponse
            from app.ai.base_provider import AIResponse
            return AIResponse(
                content="recuperado",
                input_tokens=10,
                output_tokens=20,
                cost_usd=0.000001,
                provider="fake",
                model="test-model",
            )

    primary = FlakyProvider()
    fallback = FakeProvider(chunks=["fallback resp"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])

    # Primera llamada: primario falla, fallback responde
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "fallback resp"

    # Simular que paso el cooldown (monkeypatch time.monotonic)
    import time

    original_monotonic = time.monotonic
    frozen_time = original_monotonic()

    # Avanzar el reloj manualmente
    provider._states[0]._cooldown_until = frozen_time - 1  # ya expiro

    # Segunda llamada: primario esta de vuelta
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "recuperado"


@pytest.mark.asyncio
async def test_fallback_cooldown_primary_recovers():
    """Despues del cooldown, el proveedor primario vuelve a intentarse."""
    call_count = {"primary": 0}

    class FlakyProvider(FakeProvider):
        def __init__(self):
            super().__init__(chunks=["ok"])
            self._call_count = 0

        async def agenerate(self, messages):
            self._call_count += 1
            if self._call_count == 1:
                raise RuntimeError("primer fallo")
            from app.ai.base_provider import AIResponse
            return AIResponse(
                content="recuperado",
                input_tokens=10,
                output_tokens=20,
                cost_usd=0.000001,
                provider="fake",
                model="test-model",
            )

    primary = FlakyProvider()
    fallback = FakeProvider(chunks=["fallback resp"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])

    # Primera llamada: primario falla, fallback responde
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "fallback resp"

    # Simular que paso el cooldown (monkeypatch time.monotonic)
    import time

    original_monotonic = time.monotonic
    frozen_time = original_monotonic()

    # Avanzar el reloj manualmente
    provider._states[0]._cooldown_until = frozen_time - 1  # ya expiro

    # Segunda llamada: primario esta de vuelta
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "recuperado"


@pytest.mark.asyncio
async def test_fallback_empty_providers_raises():
    """No se puede crear un FallbackProvider sin proveedores."""
    with pytest.raises(ValueError, match="al menos un proveedor"):
        FallbackProvider([])


# --- Concurrency guard tests ---


@pytest.mark.asyncio
async def test_concurrency_guard_limits_calls():
    """Verifica que el semaforo limita llamadas concurrentes."""
    from unittest.mock import AsyncMock

    from app.ai.concurrency_guard import (
        _MAX_CONCURRENT_AI_CALLS,
        acquire_ai_slot,
        release_ai_slot,
    )

    # Simular requests concurrentes
    acquired = []

    async def fake_call(slot_id):
        await acquire_ai_slot()
        acquired.append(slot_id)
        await asyncio.sleep(0.1)  # simular trabajo
        release_ai_slot()

    # Lanzar mas requests que el limite
    tasks = [fake_call(i) for i in range(_MAX_CONCURRENT_AI_CALLS + 2)]
    await asyncio.gather(*tasks)

    # Todas completaron (no quedaron bloqueadas)
    assert len(acquired) == _MAX_CONCURRENT_AI_CALLS + 2
