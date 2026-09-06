"""B1–B4: limites diarios y de turnos por conversacion (429) + no-persistencia."""

from sqlalchemy import select

from app.models.message import Message
from conftest import FakeProvider


async def _send_json(client, headers, conv_id: str, content: str = "hello"):
    return await client.post(
        f"/conversations/{conv_id}/messages",
        json={"content": content},
        headers=headers,
    )


async def _message_count(db) -> int:
    return len((await db.execute(select(Message))).scalars().all())


async def test_b1_primer_mensaje_pasa_y_persiste(
    client, auth_headers, conversation, db, fake_provider, user, session_factory
):
    fake_provider(FakeProvider(chunks=["respuesta ok"]))
    resp = await _send_json(client, auth_headers, str(conversation.id))
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_message"]["role"] == "user"
    assert body["assistant_message"]["role"] == "assistant"
    assert body["assistant_message"]["content"] == "respuesta ok"
    assert body["iterations_used"] == 1
    assert body["iterations_remaining"] == 1

    rows = (await db.execute(select(Message).order_by(Message.role))).scalars().all()
    assert [m.role.value for m in rows] == ["user", "assistant"]
    assert await _message_count(db) == 2

    from app.models.user import User

    async with session_factory() as s:
        u = (await s.execute(select(User).where(User.id == user.id))).scalar_one()
        assert u.messages_sent_today == 1


async def test_b2_quinto_mensaje_diario_429(client, auth_headers, conversation, db, user):
    from app.models.user import User

    u = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    u.messages_sent_today = 4
    await db.commit()

    resp = await _send_json(client, auth_headers, str(conversation.id))
    assert resp.status_code == 429
    assert "Volve a intentar manana" in resp.json()["detail"]
    assert await _message_count(db) == 0


async def test_b3_stream_con_quota_agotada_429(client, auth_headers, conversation, db, user):
    from app.models.user import User

    u = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    u.messages_sent_today = 4
    await db.commit()

    resp = await client.post(
        f"/conversations/{conversation.id}/messages/stream",
        json={"content": "hello"},
        headers=auth_headers,
    )
    assert resp.status_code == 429
    assert await _message_count(db) == 0


async def test_b4_conversacion_sin_turnos_429(client, auth_headers, conversation, db):
    from app.models.conversation import Conversation

    c = (
        await db.execute(select(Conversation).where(Conversation.id == conversation.id))
    ).scalar_one()
    c.iterations_used = 2
    await db.commit()

    resp = await _send_json(client, auth_headers, str(conversation.id))
    assert resp.status_code == 429
    assert "intercambios" in resp.json()["detail"]