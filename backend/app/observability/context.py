"""Request-id por peticion via contextvar.

El middleware ASGI setea el id al entrar y lo resetea al salir. Cualquier log
emitido durante el request puede leerlo (via filter/formatter) sin pasarlo
manualmente por toda la cadena de llamadas.
"""

import contextvars

_request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default="-"
)


def get_request_id() -> str:
    """Devuelve el request-id actual ('-' si no hay request en curso)."""
    return _request_id_var.get()


def set_request_id(request_id: str) -> contextvars.Token:
    """Setea el request-id del contexto actual y devuelve el token para resetear."""
    return _request_id_var.set(request_id)


def reset_request_id(token: contextvars.Token) -> None:
    """Restaura el request-id previo al request."""
    _request_id_var.reset(token)
