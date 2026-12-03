"""Cookies segun entorno: dev (http) = sin Secure, prod (https) = Secure.

Cubre el criterio de Fase "env":
- `cookie_secure_for_origin` decide la Secure flag por el esquema del frontend.
- `/auth/anonymous` setea las cookies con Secure=False cuando el request viene
  de http (localhost/LAN) y con Secure=True si el origen es https.
"""

from app.config import settings
from app.core.cookies import (
    cookie_secure_for_origin,
    is_allowed_frontend_origin,
)


async def test_cookie_secure_origen_http_es_falso():
    assert cookie_secure_for_origin("http://localhost:3000") is False
    assert cookie_secure_for_origin("http://localhost:3001") is False
    assert cookie_secure_for_origin("http://192.168.1.36:3000") is False


async def test_cookie_secure_origen_https_es_true():
    # aunque el entorno sea dev, si el frontend pidio por https la cookie va Secure
    assert cookie_secure_for_origin("https://app.example.com") is True


async def test_cookie_secure_sin_origen_usa_default_del_entorno():
    # en dev (tests) el default es False; en prod seria True
    assert cookie_secure_for_origin(None) is settings.cookie_secure_default
    assert settings.cookie_secure_default is False


async def test_origin_cookie_con_schemas_invalidos_cae_al_default():
    # sin esquema reconocible (o scheme raro) -> default del entorno
    assert cookie_secure_for_origin("") is settings.cookie_secure_default


async def test_is_allowed_frontend_origin_dev_acepta_localhost_y_lan():
    assert is_allowed_frontend_origin("http://localhost:3000") is True
    assert is_allowed_frontend_origin("http://localhost:3001") is True
    assert is_allowed_frontend_origin("http://192.168.1.36:3000") is True


async def test_is_allowed_frontend_origin_rechaza_origenes_ajenos():
    assert is_allowed_frontend_origin("https://evil.example.com") is False
    assert is_allowed_frontend_origin("http://localhost:3000@evil.example.com") is False
    assert is_allowed_frontend_origin("http://localhost:3000.evil.example.com") is False
    assert is_allowed_frontend_origin("http://localhost:4000") is False
    assert is_allowed_frontend_origin(None) is False


async def test_anonymous_desde_http_no_setea_secure(client):
    resp = await client.post(
        "/v1/auth/anonymous", headers={"origin": "http://192.168.1.36:3000"}
    )
    assert resp.status_code == 200
    joined = "\n".join(resp.headers.get_list("set-cookie")).lower()
    assert "access_token=" in joined
    assert "secure" not in joined


async def test_anonymous_desde_https_setea_secure(client):
    resp = await client.post(
        "/v1/auth/anonymous", headers={"origin": "https://app.example.com"}
    )
    assert resp.status_code == 200
    joined = "\n".join(resp.headers.get_list("set-cookie")).lower()
    assert "access_token=" in joined
    assert "secure" in joined