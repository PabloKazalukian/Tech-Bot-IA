"""B5–B8: streaming SSE (feliz, fallo del provider, respuesta vacia) e invariante
"no se cobra si falla" (rollback sin persistencia ni incrementos)."""

import json

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models.conversation import Conversation
from app.models.message import Message
from app.models.user import User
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