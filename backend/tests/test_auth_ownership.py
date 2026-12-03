"""B9–B10: auth (401) y ownership (404 para conversaciones ajenas)."""

from sqlalchemy import select

from app.models.conversation import Conversation


async def test_b9_sin_token_401_y_token_invalido_401(client):
    resp = await client.get("/v1/conversations")
    assert resp.status_code == 401

    bad = {"Authorization": "Bearer token.invalido"}
    resp = await client.get("/v1/conversations", headers=bad)
    assert resp.status_code == 401


async def test_b10_conversacion_ajena_404(client, db, user, auth_headers, fake_provider):
    from app.models.user import User

    otro = User(messages_sent_today=0)
    db.add(otro)
    await db.commit()
    await db.refresh(otro)
    conv_ajena = Conversation(user_id=otro.id, title="de otro")
    db.add(conv_ajena)
    await db.commit()
    await db.refresh(conv_ajena)

    hid = str(conv_ajena.id)

    resp = await client.get(f"/v1/conversations/{hid}/messages", headers=auth_headers)
    assert resp.status_code == 404

    resp = await client.patch(
        f"/v1/conversations/{hid}", json={"title": "nope"}, headers=auth_headers
    )
    assert resp.status_code == 404

    resp = await client.delete(f"/v1/conversations/{hid}", headers=auth_headers)
    assert resp.status_code == 404

    # el dueño puede verla y NO debe aparecer en la lista del usuario A
    resp = await client.get("/v1/conversations", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert all(c["id"] != hid for c in data["items"])

    # sobrevive intacta para su dueño
    from app.auth.jwt_handler import create_access_token

    headers_otro = {"Authorization": f"Bearer {create_access_token(otro.id)}"}
    resp = await client.get("/v1/conversations", headers=headers_otro)
    assert resp.status_code == 200
    data = resp.json()
    assert any(c["id"] == hid for c in data["items"])