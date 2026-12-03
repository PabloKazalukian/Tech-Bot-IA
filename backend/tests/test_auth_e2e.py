"""E2E/integracion del flujo de auth: anonimo -> registro -> sesion -> logout -> login -> /me.

Corre la app real in-process (httpx.AsyncClient + ASGITransport) contra el
Postgres de test, sin red ni server externo. Nota: httpx no reenvia cookies
`Secure` sobre http://, asi que parseamos los Set-Cookie y los mandamos
explicitamente como header `Cookie` (mismo criterio que test_device_session).
Ademas limpiamos el cookie jar del client en cada request para que el unico
canal de cookies sea el header explicito (flujo determinista).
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


async def _request(
    client,
    method: str,
    url: str,
    cookies: dict[str, str] | None = None,
    **kwargs,
):
    """Request con el jar limpio: las cookies van solo por header explicito."""
    client.cookies.clear()
    provided = dict(kwargs.pop("headers", {}))
    provided.update(_cookie_header(cookies or {}))
    return await client.request(method, url, headers=provided, **kwargs)


async def test_auth_flujo_completo_registro_sesion_login(client, session_factory):
    # --- 1. Primer contacto: sesion anonima con cookies httpOnly ---
    resp = await _request(client, "POST", "/v1/auth/anonymous")
    assert resp.status_code == 200
    anon_id = resp.json()["anonymous_id"]
    anon_cookies = _cookies_from(resp)
    assert "device_id" in anon_cookies
    assert "access_token" in anon_cookies

    # /me sin cookie -> sin sesion
    assert (await _request(client, "GET", "/v1/auth/me")).status_code == 401

    # --- 2. Registro: upgradea la cuenta anonima del dispositivo ---
    resp = await _request(
        client,
        "POST",
        "/v1/auth/register",
        json={
            "email": "e2e@test.com",
            "password": "super-secret",
            "display_name": "E2E",
        },
        cookies=anon_cookies,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "e2e@test.com"
    assert body["display_name"] == "E2E"
    assert body["is_registered"] is True
    # el anonymous_id es el MISMO: se upgradeo la cuenta anonima, no se creo otra
    assert str(body["anonymous_id"]) == str(anon_id)

    reg_cookies = _cookies_from(resp)
    assert reg_cookies["device_id"] == anon_cookies["device_id"]

    # --- 3. /me con la cookie de sesion del registro -> usuario registrado ---
    me = await _request(client, "GET", "/v1/auth/me", cookies=reg_cookies)
    assert me.status_code == 200
    assert me.json()["email"] == "e2e@test.com"
    assert me.json()["is_registered"] is True
    assert me.json()["daily_message_limit"] > 0

    # --- 4. Logout: genera una cuenta anonima NUEVA (no revive la previa) ---
    resp = await _request(client, "POST", "/v1/auth/logout", cookies=reg_cookies)
    assert resp.status_code == 200
    logout_cookies = _cookies_from(resp)
    assert str(resp.json()["anonymous_id"]) != str(anon_id)
    assert logout_cookies["device_id"] == reg_cookies["device_id"]

    # --- 5. Login con credenciales -> vuelve a la cuenta registrada ---
    resp = await _request(
        client,
        "POST",
        "/v1/auth/login",
        json={"email": "e2e@test.com", "password": "super-secret"},
        cookies=logout_cookies,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "e2e@test.com"
    assert body["is_registered"] is True
    # reaparece la cuenta registrada original (mismo anonymous_id)
    assert str(body["anonymous_id"]) == str(anon_id)

    login_cookies = _cookies_from(resp)
    assert login_cookies["device_id"] == logout_cookies["device_id"]

    me = await _request(client, "GET", "/v1/auth/me", cookies=login_cookies)
    assert me.status_code == 200
    assert me.json()["email"] == "e2e@test.com"

    # --- 6. Persistencia: una sola fila registrada + la anonima del logout ---
    async with session_factory() as s:
        registered = (
            await s.execute(select(User).where(User.email == "e2e@test.com"))
        ).scalars().all()
        all_users = (await s.execute(select(User))).scalars().all()
    assert len(registered) == 1
    # la registrada es la anonima inicial (se upgradeo, mismo anonymous_id);
    # el logout dejo una cuenta anonima nueva huerfana -> 2 filas totales
    assert len(all_users) == 2


async def test_auth_login_credenciales_incorrectas_401(client, session_factory):
    await _request(
        client,
        "POST",
        "/v1/auth/register",
        json={"email": "mal@test.com", "password": "super-secret"},
    )
    resp = await _request(
        client,
        "POST",
        "/v1/auth/login",
        json={"email": "mal@test.com", "password": "incorrecta"},
    )
    assert resp.status_code == 401
    assert "incorrectos" in resp.json()["detail"]
    # no se entrega cookie de sesion
    assert "access_token=" not in "\n".join(resp.headers.get_list("set-cookie"))


async def test_auth_registro_email_duplicado_409(client):
    await _request(
        client,
        "POST",
        "/v1/auth/register",
        json={"email": "dup2@test.com", "password": "super-secret"},
    )
    resp = await _request(
        client,
        "POST",
        "/v1/auth/register",
        json={"email": "dup2@test.com", "password": "otra-secret"},
    )
    assert resp.status_code == 409