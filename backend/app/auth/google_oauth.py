"""
Nota: "Passport" es una libreria de autenticacion propia del ecosistema Node.js.
En Python/FastAPI el equivalente estandar es Authlib (OAuth2 client) + python-jose
para emitir nuestros propios JWT. Esta funcion resuelve el flujo "Login with Google".
"""

from authlib.integrations.starlette_client import OAuth

from app.config import settings

oauth = OAuth()
oauth.register(
    name="google",
    client_id=settings.GOOGLE_CLIENT_ID,
    client_secret=settings.GOOGLE_CLIENT_SECRET,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)
