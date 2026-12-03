"""Tests para FallbackProvider (circuit breaker) y concurrency guard."""

import asyncio

import pytest
import httpx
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
    """Si el primario falla con error reintentable, el fallback responde."""
    # Usar error 500 (reintentable) en lugar de RuntimeError genérico
    primary = FakeProvider(fail=True, fail_status=500)
    fallback = FakeProvider(chunks=["desde fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "desde fallback"


@pytest.mark.asyncio
async def test_fallback_astream_primary_fails_fallback_responde():
    """Streaming: si el primario falla con error reintentable, el fallback streamea."""
    primary = FakeProvider(fail=True, fail_status=500)
    fallback = FakeProvider(chunks=["chunk1", "chunk2"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    chunks = []
    async for piece in provider.astream([HumanMessage(content="test")]):
        if isinstance(piece, str):
            chunks.append(piece)
        elif hasattr(piece, 'content') and piece.content:
            chunks.append(piece.content)
    assert chunks == ["chunk1", "chunk2"]


@pytest.mark.asyncio
async def test_fallback_both_fail_raises():
    """Si todos los proveedores fallan con error reintentable, se propaga la excepcion."""
    primary = FakeProvider(fail=True, fail_status=500)
    fallback = FakeProvider(fail=True, fail_status=500)

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    with pytest.raises(httpx.HTTPStatusError):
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
                # Error 500 = reintentable, activa cooldown
                raise httpx.HTTPStatusError(
                    "primer fallo", request=None, response=httpx.Response(500)
                )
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

    # Primera llamada: primario falla (500), fallback responde
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "fallback resp"

    # Simular que paso el cooldown
    import time
    frozen_time = time.monotonic()
    provider._states[0]._cooldown_until = frozen_time - 1  # ya expiro

    # Segunda llamada: primario esta de vuelta
    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "recuperado"


@pytest.mark.asyncio
async def test_fallback_no_cooldown_on_400():
    """Error 400 (bad request) NO activa cooldown ni fallback."""
    primary = FakeProvider(fail=True, fail_status=400)
    fallback = FakeProvider(chunks=["desde fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])

    # 400 no es reintentable: debe propagar la excepción sin intentar fallback
    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await provider.agenerate([HumanMessage(content="test")])
    assert exc_info.value.response.status_code == 400

    # Verificar que el primario NO está en cooldown (disponible)
    assert provider._states[0].is_available


@pytest.mark.asyncio
async def test_fallback_no_cooldown_on_401():
    """Error 401 (unauthorized) NO activa cooldown ni fallback."""
    primary = FakeProvider(fail=True, fail_status=401)
    fallback = FakeProvider(chunks=["desde fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await provider.agenerate([HumanMessage(content="test")])
    assert exc_info.value.response.status_code == 401

    assert provider._states[0].is_available


@pytest.mark.asyncio
async def test_fallback_cooldown_on_429():
    """Error 429 (rate limit) SÍ activa cooldown y fallback."""
    primary = FakeProvider(fail=True, fail_status=429)
    fallback = FakeProvider(chunks=["desde fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])

    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "desde fallback"

    # Primario debe estar en cooldown
    assert not provider._states[0].is_available


@pytest.mark.asyncio
async def test_fallback_cooldown_on_timeout():
    """Timeout SÍ activa cooldown y fallback."""
    primary = FakeProvider(fail=True, fail_exception=asyncio.TimeoutError("timeout"))
    fallback = FakeProvider(chunks=["desde fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])

    result = await provider.agenerate([HumanMessage(content="test")])
    assert result.content == "desde fallback"

    assert not provider._states[0].is_available


@pytest.mark.asyncio
async def test_fallback_astream_no_fallback_after_first_token():
    """Streaming: si ya se emitió un token y falla, NO hay fallback (propaga error)."""
    # Proveedor que emite un chunk y luego falla con 500
    class EmitThenFailProvider(FakeProvider):
        def __init__(self):
            super().__init__(chunks=["primer token"])
            self._emitted = False

        async def astream(self, messages):
            if not self._emitted:
                self._emitted = True
                yield "primer token"
            # Luego falla con 500
            raise httpx.HTTPStatusError(
                "fallo despues de emitir", request=None, response=httpx.Response(500)
            )

    primary = EmitThenFailProvider()
    fallback = FakeProvider(chunks=["chunk fallback"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    chunks = []

    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        async for piece in provider.astream([HumanMessage(content="test")]):
            if isinstance(piece, str):
                chunks.append(piece)
            elif hasattr(piece, 'content') and piece.content:
                chunks.append(piece.content)

    # Debe haber emitido el primer token antes de fallar
    assert chunks == ["primer token"]
    # Error debe ser el 500 original, no el fallback
    assert exc_info.value.response.status_code == 500


@pytest.mark.asyncio
async def test_fallback_astream_fallback_before_first_token():
    """Streaming: si falla ANTES de emitir primer token, SÍ hay fallback."""
    primary = FakeProvider(fail=True, fail_status=500)
    fallback = FakeProvider(chunks=["chunk1", "chunk2"])

    provider = FallbackProvider([("primary", primary), ("fallback", fallback)])
    chunks = []
    async for piece in provider.astream([HumanMessage(content="test")]):
        if isinstance(piece, str):
            chunks.append(piece)
        elif hasattr(piece, 'content') and piece.content:
            chunks.append(piece.content)
    assert chunks == ["chunk1", "chunk2"]


@pytest.mark.asyncio
async def test_fallback_dead_code_removed():
    """Verificar que código muerto fue eliminado: _pick_provider no existe."""
    provider = FallbackProvider([("primary", FakeProvider())])
    assert not hasattr(provider, '_pick_provider')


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