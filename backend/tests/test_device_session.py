"""Fase 1: sesion por cookie de dispositivo persistente + flujo de logout.

Cubre los criterios de aceptacion:
- El JWT no viaja en la URL ni en el body de /auth/anonymous (va en cookie httpOnly).
- Reabrir el browser (misma cookie device_id) mantiene la misma cuenta anonima.
- Logout genera una cuenta anonima NUEVA (no revive la previa).
- El limite diario TRIAL (anonimo) es mas bajo que el de REGISTERED.

Nota: httpx no reenvia cookies `Secure` sobre http://, asi que los tests
parsean los Set-Cookie y los mandan explicitamente como header `Cookie`.
"""

import uuid

from sqlalchemy import select

from app.models.user import User
from conftest import FakeProvider


def _cookies_from(response) -> dict[str, str]:
    """Extrae name=value de cada Set-Cookie de la respuesta."""
    out: dict[str, str] = {}
    for raw in response.headers.get_list("set-cookie"):
        name, _, rest = raw.partition("=")
        value = rest.split(";", 1)[0]
        out[name.strip()] = value
    return out


def _cookie_header(cookies: dict[str, str]) -> dict[str, str]:
    if not cookies:
        return {}
    return {"cookie": "; ".join(f"{k}={v}" for k, v in cookies.items())}


async def test_anonimo_setea_cookies_http_only_y_no_expone_token(client):
    resp = await client.post("/v1/auth/anonymous")
    assert resp.status_code == 200
    body = resp.json()
    assert "anonymous_id" in body
    assert "access_token" not in body  # el JWT no viaja en el body (siempre cookie)

    set_cookies = resp.headers.get_list("set-cookie")
    joined = "\n".join(set_cookies).lower()
    assert "access_token=" in joined
    assert "device_id=" in joined
    assert "httponly" in joined
    assert "samesite=lax" in joined
    # dev (http localhost/LAN): cookies SIN Secure, si no el browser las descarta
    assert "secure" not in joined

    # expiracion larga: ~1 anio en la cookie de sesion/dispositivo
    assert "max-age=3153600" in joined or "max-age=31536000" in joined


async def test_misma_cookie_de_dispositivo_reusa_la_misma_cuenta(client):
    resp1 = await client.post("/v1/auth/anonymous")
    anon1 = resp1.json()["anonymous_id"]
    cookies = _cookies_from(resp1)
    assert "device_id" in cookies

    # "reabrir el browser": mismo device_id, sin token del body -> misma cuenta
    resp2 = await client.post("/v1/auth/anonymous", headers=_cookie_header(cookies))
    assert resp2.status_code == 200
    assert resp2.json()["anonymous_id"] == anon1


async def test_logout_genera_cuenta_anonima_nueva_y_no_revive_la_previa(client, session_factory):
    resp1 = await client.post("/v1/auth/anonymous")
    anon_before = resp1.json()["anonymous_id"]
    cookies = _cookies_from(resp1)

    resp_logout = await client.post("/v1/auth/logout", headers=_cookie_header(cookies))
    assert resp_logout.status_code == 200
    anon_after = resp_logout.json()["anonymous_id"]
    assert anon_after != anon_before
    logout_cookies = _cookies_from(resp_logout)
    # el dispositivo es el mismo; la cuenta es nueva
    assert logout_cookies.get("device_id") == cookies.get("device_id")

    # decision de diseno: NO se revive la cuenta previa al login
    resp3 = await client.post("/v1/auth/anonymous", headers=_cookie_header(logout_cookies))
    assert resp3.json()["anonymous_id"] == anon_after

    # ambas cuentas existen en la base; la vieja quedo huerfana (no borrada)
    async with session_factory() as s:
        ids = (await s.execute(select(User.anonymous_id))).scalars().all()
    assert {str(uid) for uid in ids} >= {anon_before, anon_after}


async def test_me_funciona_con_cookie_de_sesion(client):
    resp = await client.post("/v1/auth/anonymous")
    cookies = _cookies_from(resp)

    resp_me = await client.get("/v1/auth/me", headers=_cookie_header(cookies))
    assert resp_me.status_code == 200
    assert resp_me.json()["anonymous_id"] == resp.json()["anonymous_id"]
    assert resp_me.json()["is_registered"] is False


async def test_limite_trial_mas_bajo_que_registered(
    client, db, user, conversation, fake_provider
):
    """Anonimo pega el limite TRIAL antes que un REGISTERED con el mismo contador."""
    from app.auth.jwt_handler import create_access_token

    fake_provider(FakeProvider(chunks=["ok"]))
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}

    u = (await db.execute(select(User).where(User.id == user.id))).scalar_one()
    u.messages_sent_today = 2  # = MAX_MESSAGES_PER_DAY_TRIAL (settings de tests)
    u.is_registered = False
    await db.commit()

    resp = await client.post(
        f"/v1/conversations/{conversation.id}/messages",
        json={"content": "hola"},
        headers=headers,
    )
    assert resp.status_code == 429

    # registrado con el mismo contador NO llega al limite (REGISTERED=4)
    u.is_registered = True
    await db.commit()
    resp = await client.post(
        f"/v1/conversations/{conversation.id}/messages",
        json={"content": "hola"},
        headers=headers,
    )
    assert resp.status_code == 200