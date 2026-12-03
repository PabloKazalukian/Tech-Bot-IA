"""Configuracion de logging estructurado (JSON en prod, plain en dev).

Ambos formatos incluyen el `request_id` del contexto. En produccion se emite
una linea JSON por evento, facil de ingerir por Loki/ELK/CloudWatch.
"""

import json
import logging
import sys

from app.observability.context import get_request_id

# Atributos propios de LogRecord que NO deben ir como "extras" en el JSON.
_RESERVED_ATTRS = {
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "message",
    "asctime",
    "request_id",
    "taskName",
}


class RequestIdFilter(logging.Filter):
    """Inyecta el request-id del contexto si el record no lo trae."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = get_request_id()
        return True


class JsonFormatter(logging.Formatter):
    """Una linea JSON por log, con timestamp, nivel, logger, mensaje y extras."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", get_request_id()),
        }
        # Agregar cualquier campo extra pasado via `extra={...}`.
        for key, value in record.__dict__.items():
            if key in _RESERVED_ATTRS or key.startswith("_"):
                continue
            payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class PlainFormatter(logging.Formatter):
    """Formato legible para desarrollo, incluyendo el request-id."""

    def format(self, record: logging.LogRecord) -> str:
        request_id = getattr(record, "request_id", get_request_id())
        base = (
            f"{self.formatTime(record, '%H:%M:%S')} "
            f"{record.levelname:<8} [req={request_id}] "
            f"{record.name}: {record.getMessage()}"
        )
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


def configure_logging(
    level: int = logging.INFO, json_logs: bool | None = None
) -> None:
    """Configura el root logger una sola vez (idempotente).

    Si `json_logs` es None se decide por entorno: JSON fuera de development.
    No elimina handlers existentes (p. ej. los de pytest/caplog).
    """
    root = logging.getLogger()

    # Idempotente: no reconfigurar si ya instalamos nuestro handler.
    if any(getattr(handler, "_observability_handler", False) for handler in root.handlers):
        return

    if json_logs is None:
        from app.config import settings

        json_logs = not settings.is_dev

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(JsonFormatter() if json_logs else PlainFormatter())
    handler._observability_handler = True  # type: ignore[attr-defined]

    root.addHandler(handler)
    root.setLevel(level)
