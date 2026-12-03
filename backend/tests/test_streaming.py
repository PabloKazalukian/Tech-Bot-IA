"""B5–B9: streaming SSE (feliz, fallo del provider, respuesta vacia, desconexion
de cliente) e invariante "no se cobra si falla" (rollback sin persistencia ni
incrementos)."""

import asyncio
import json

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User
from app.schemas.schemas import MessageIn
from app.services.chat_service import ChatService
from conftest import FakeProvider


async def _read_sse(resp) -> list[dict]:
    body = (await resp.aread()).decode()
    events = []
    for block in body.split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data:"):
                events.append(json.loads(line[len("data:"):].strip()))
    return events


async def _rows(session_factory):
    async with session_factory() as s:
        return (await s.execute(select(Message).order_by(Message.id))).scalars().all()


async def test_b5_stream_feliz_persiste_e_incrementa(
    client, auth_headers, conversation, db, fake_provider, user, session_factory
):
    fake_provider(FakeProvider(chunks=["A", "B", "C"]))
    resp = await client.post(
        f"/v1/conversations/{conversation.id}/messages/stream",
        json={"content": "hello stream"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = await _read_sse(resp)
    types = [e["type"] for e in events]
    assert types[0] == "meta"
    assert types[-1] == "done"
    assert "token" in types
    assert all(e["type"] == "token" for e in events[1:-1]), f"Unexpected event types: {types}"
    assert "".join(e["content"] for e in events if e["type"] == "token") == "ABC"

    done = events[-1]
    assert done["user_message"]["content"] == "hello stream"
    assert done["assistant_message"]["content"] == "ABC"
    assert done["iterations_used"] == 1
    assert done["iterations_remaining"] == 1

    rows = await _rows(session_factory)
    assert len(rows) == 2
    assert {m.role.value for m in rows} == {"user", "assistant"}
    async with session_factory() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert u.messages_sent_today == 1


async def test_b6_provider_falla_rollback_sin_cobrar(
    client, auth_headers, conversation, db, fake_provider, user, session_factory
):
    fake_provider(FakeProvider(fail=True))
    resp = await client.post(
        f"/v1/conversations/{conversation.id}/messages/stream",
        json={"content": "esto fallara"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    events = await _read_sse(resp)
    assert events[-1]["type"] == "error"
    assert "error" in {e["type"] for e in events}
    # ni siquiera llegó el doble into: no hubo done ni mensajes persistidos
    assert await _rows(session_factory) == []
    async with session_factory() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert u.messages_sent_today == 0
        c = (await s.execute(select(Conversation))).scalar_one()
        assert c.iterations_used == 0


async def test_b7_stream_vacio_502_rollback(
    client, auth_headers, conversation, db, fake_provider, user, session_factory
):
    fake_provider(FakeProvider(chunks=["", "   "]))
    resp = await client.post(
        f"/v1/conversations/{conversation.id}/messages/stream",
        json={"content": "respuesta vacia"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    events = await _read_sse(resp)
    assert events[-1]["type"] == "error"
    assert await _rows(session_factory) == []
    async with session_factory() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert u.messages_sent_today == 0


async def test_b8_unidad_sse_y_verificacion():
    from app.routers.chat_router import _sse
    from app.services.chat_service import ChatService

    assert _sse({"type": "token", "content": "x"}) == (
        'data: {"type": "token", "content": "x"}\n\n'
    )
    assert ChatService._verify_ai_response("   ok text  ") == "ok text"
    with pytest.raises(HTTPException):
        ChatService._verify_ai_response("")
    with pytest.raises(HTTPException):
        ChatService._verify_ai_response("   \n  ")


class _HangingStreamProvider(FakeProvider):
    """Emite un token y luego queda colgado esperando (simula stream abierto).

    Permite cancelar la task para emular la desconexión del cliente mid-stream.
    """

    def __init__(self) -> None:
        super().__init__(chunks=["parcial"])
        self.started = asyncio.Event()

    async def astream(self, messages):
        yield "parcial"
        self.started.set()
        # Nunca termina: la única salida es la cancelación de la task
        await asyncio.Event().wait()


async def test_b9_client_disconnect_rollback_quota(
    db, conversation, user, fake_provider, session_factory
):
    """B9: si el cliente se desconecta mid-stream (task cancelada), se libera el
    cupo del semáforo, se devuelve la cuota y NO se persiste la respuesta parcial."""
    from app.ai.concurrency_guard import _get_semaphore
    from app.models.conversation import Conversation as Conv

    hanging = _HangingStreamProvider()
    fake_provider(hanging)

    service = ChatService(db)
    conv, current_user = await service.validate_and_reserve_quota(conversation.id, user)

    payload = MessageIn(content="hola, me voy a desconectar")
    chat_stream = service.send_message_stream(
        conversation.id, payload, current_user, conversation=conv, user=current_user
    )

    sem = _get_semaphore()
    slots_before = sem._value  # asyncio.Semaphore expone _value (uso interno, solo test)

    async def consume():
        async for _event in chat_stream:
            pass

    task = asyncio.create_task(consume())
    # Esperar a que el provider empiece a streamear (ya emitió el primer token)
    await asyncio.wait_for(hanging.started.wait(), timeout=5.0)

    # Simular desconexión del cliente
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    # El semáforo se liberó exactamente una vez
    assert sem._value == slots_before

    # No se persistió nada y la cuota volvió a 0
    assert await _rows(session_factory) == []
    async with session_factory() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert u.messages_sent_today == 0
        c = (await s.execute(select(Conv))).scalar_one()
        assert c.iterations_used == 0


async def test_b10_semaphore_released_on_stream_success(
    db, conversation, user, fake_provider, session_factory
):
    """B10: un stream exitoso libera el slot del semáforo (no hay leak)."""
    from app.ai.concurrency_guard import _get_semaphore

    fake_provider(FakeProvider(chunks=["A", "B", "C"]))

    service = ChatService(db)
    conv, current_user = await service.validate_and_reserve_quota(conversation.id, user)

    sem = _get_semaphore()
    slots_before = sem._value

    events = []
    async for event in service.send_message_stream(
        conversation.id,
        MessageIn(content="hola stream"),
        current_user,
        conversation=conv,
        user=current_user,
    ):
        events.append(event)

    assert events[-1]["type"] == "done"
    # El semáforo quedó como estaba (slot liberado tras el éxito)
    assert sem._value == slots_before