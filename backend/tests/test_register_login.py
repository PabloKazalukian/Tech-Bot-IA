"""Registro y login manual (email + contraseña, Fase manual).

Cubre:
- Registro crea un usuario REGISTERED con password_hash y cookie de sesion.
- Registro con email ya usado -> 409.
- Registro upgradea la cuenta anonima del dispositivo (misma cookie device_id).
- Login valida credenciales y entrega cookie de sesion.
- Login con credenciales invalidas -> 401.
"""

from sqlalchemy import select

from app.models.user import User


def _cookies_from(response) -> dict[str, str]:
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


async def test_registro_crea_cuenta_registrada_con_cookie(client, session_factory):
    resp = await client.post(
        "/v1/auth/register",
        json={"email": "dev@test.com", "password": "super-secret", "display_name": "Dev"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "dev@test.com"
    assert body["is_registered"] is True
    assert body["display_name"] == "Dev"

    joined = "\n".join(resp.headers.get_list("set-cookie")).lower()
    assert "access_token=" in joined
    assert "httponly" in joined
    assert "secure" not in joined  # dev en http

    async with session_factory() as s:
        user = (await s.execute(select(User).where(User.email == "dev@test.com"))).scalar_one()
    assert user.password_hash
    assert user.password_hash != "super-secret"
    # el hash se puede verificar contra la contrasena original
    from app.auth.password import verify_password

    assert await verify_password("super-secret", user.password_hash)


async def test_registro_email_duplicado_409(client):
    resp = await client.post(
        "/v1/auth/register",
        json={"email": "dup@test.com", "password": "super-secret"},
    )
    assert resp.status_code == 200

    resp2 = await client.post(
        "/v1/auth/register",
        json={"email": "dup@test.com", "password": "otra-pass"},
    )
    assert resp2.status_code == 409


async def test_registro_upgradea_cuenta_anonima_del_dispositivo(client, session_factory):
    # primero sesion anonima
    resp_anon = await client.post("/v1/auth/anonymous")
    anon_id = resp_anon.json()["anonymous_id"]
    cookies = _cookies_from(resp_anon)

    # registrarse con la misma cookie del dispositivo
    resp = await client.post(
        "/v1/auth/register",
        json={"email": "upgrade@test.com", "password": "super-secret"},
        headers=_cookie_header(cookies),
    )
    assert resp.status_code == 200
    assert resp.json()["is_registered"] is True
    assert resp.json()["email"] == "upgrade@test.com"

    async with session_factory() as s:
        rows = (
            await s.execute(select(User).where(User.email == "upgrade@test.com"))
        ).scalars().all()
    assert len(rows) == 1
    assert str(rows[0].anonymous_id) == anon_id  # la misma cuenta, ahora registrada


async def test_login_valida_credenciales_y_entrega_cookie(client):
    await client.post(
        "/v1/auth/register",
        json={"email": "login@test.com", "password": "super-secret"},
    )

    resp = await client.post(
        "/v1/auth/login",
        json={"email": "login@test.com", "password": "super-secret"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_registered"] is True
    assert body["email"] == "login@test.com"

    joined = "\n".join(resp.headers.get_list("set-cookie")).lower()
    assert "access_token=" in joined
    assert "httponly" in joined

    # el /me con esa cookie devuelve el usuario registrado
    cookies = _cookies_from(resp)
    me = await client.get("/v1/auth/me", headers=_cookie_header(cookies))
    assert me.status_code == 200
    assert me.json()["email"] == "login@test.com"
    assert me.json()["is_registered"] is True


async def test_login_contrasena_incorrecta_401(client):
    await client.post(
        "/v1/auth/register",
        json={"email": "wrong@test.com", "password": "super-secret"},
    )

    resp = await client.post(
        "/v1/auth/login",
        json={"email": "wrong@test.com", "password": "incorrecta"},
    )
    assert resp.status_code == 401
    assert "incorrectos" in resp.json()["detail"]


async def test_login_email_inexistente_401(client):
    resp = await client.post(
        "/v1/auth/login",
        json={"email": "no-existe@test.com", "password": "cualquiera"},
    )
    assert resp.status_code == 401


async def test_registro_contrasena_corta_422(client):
    resp = await client.post(
        "/v1/auth/register",
        json={"email": "corto@test.com", "password": "123"}
    )
    assert resp.status_code == 422