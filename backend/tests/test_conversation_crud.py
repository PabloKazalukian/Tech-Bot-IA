"""B12: CRUD de conversaciones (crear/listar/renombrar/borrar + validacion)."""

import uuid


async def test_b12_crud_conversaciones(client, auth_headers, fake_provider):
    # crear
    resp = await client.post(
        "/v1/conversations",
        json={"title": "Mi conv", "topic": "english_practice"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    conv = resp.json()
    assert conv["title"] == "Mi conv"
    assert conv["iterations_used"] == 0
    assert conv["iterations_remaining"] == 2
    cid = conv["id"]

    # titulo por defecto
    resp = await client.post("/v1/conversations", json={}, headers=auth_headers)
    assert resp.status_code == 201
    assert resp.json()["title"] == "Nueva conversación"

    # listar: las dos, la mas nueva primero
    resp = await client.get("/v1/conversations", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    titles = [c["title"] for c in data["items"]]
    assert titles == ["Nueva conversación", "Mi conv"]

    # borradores: mensajes de una conversacion nueva
    resp = await client.get(f"/v1/conversations/{cid}/messages", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"] == []

    # renombrar
    resp = await client.patch(
        f"/v1/conversations/{cid}", json={"title": "Renombrada"}, headers=auth_headers
    )
    assert resp.status_code == 200
    assert resp.json()["title"] == "Renombrada"
    resp = await client.get("/v1/conversations", headers=auth_headers)
    data = resp.json()
    assert any(c["title"] == "Renombrada" for c in data["items"])

    # titulo vacio invalido → 422 (los espacios pasan, se guardan recortados)
    resp = await client.patch(
        f"/v1/conversations/{cid}", json={"title": ""}, headers=auth_headers
    )
    assert resp.status_code == 422

    # borrar → 204, luego 404 y fuera de la lista
    resp = await client.delete(f"/v1/conversations/{cid}", headers=auth_headers)
    assert resp.status_code == 204
    resp = await client.delete(f"/v1/conversations/{cid}", headers=auth_headers)
    assert resp.status_code == 404
    resp = await client.get("/v1/conversations", headers=auth_headers)
    data = resp.json()
    assert all(c["id"] != cid for c in data["items"])

    # id inexistente en GET → 404
    resp = await client.get(
        f"/v1/conversations/{uuid.uuid4()}/messages", headers=auth_headers
    )
    assert resp.status_code == 404