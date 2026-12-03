"""Rate limiting para endpoints de autenticación basado en IP hash.

Usa ventana deslizante con Redis en memoria (diccionario) para simplicidad.
En producción con múltiples workers, migrar a Redis real.
"""

import time
from collections import defaultdict
from dataclasses import dataclass, field
from threading import Lock

from fastapi import HTTPException, Request, status

from app.core.device_cookie import get_client_ip
from app.core.ip_hash import hash_ip
from app.config import settings


@dataclass
class _WindowCounter:
    """Contador para una ventana de tiempo específica."""
    count: int = 0
    window_start: float = field(default_factory=time.monotonic)


class AuthRateLimiter:
    """Rate limiter por ip_hash con múltiples ventanas deslizantes.

    Límites por defecto (configurables via settings):
    - 5 requests por minuto
    - 20 requests por hora
    - 50 requests por día
    """

    # (ventana_segundos, max_requests)
    WINDOWS: list[tuple[int, int]] = [
        (60, 5),        # 5 req/min
        (3600, 20),     # 20 req/hora
        (86400, 50),    # 50 req/día
    ]

    def __init__(self) -> None:
        # Estructura: {ip_hash: {window_seconds: _WindowCounter}}
        self._counters: dict[str, dict[int, _WindowCounter]] = defaultdict(dict)
        self._lock = Lock()

    def _get_ip_hash(self, request: Request) -> str:
        """Obtiene el hash de IP del request."""
        client_ip = get_client_ip(request)
        if not client_ip:
            return "unknown"
        return hash_ip(client_ip)

    def _cleanup_expired(self, ip_hash: str, now: float) -> None:
        """Limpia contadores de ventanas expiradas para un ip_hash."""
        if ip_hash not in self._counters:
            return
        windows = self._counters[ip_hash]
        expired = [
            ws for ws, counter in windows.items()
            if now - counter.window_start >= ws
        ]
        for ws in expired:
            del windows[ws]

    def check(self, request: Request) -> None:
        """Verifica rate limits para el request.

        Lanza HTTPException 429 si se excede algún límite.
        En modo desarrollo (tests) se saltea el rate limit.
        """
        # Saltear rate limit en desarrollo/tests
        if settings.is_dev:
            return

        ip_hash = self._get_ip_hash(request)
        now = time.monotonic()

        with self._lock:
            self._cleanup_expired(ip_hash, now)

            windows = self._counters[ip_hash]

            for window_seconds, max_requests in self.WINDOWS:
                counter = windows.get(window_seconds)
                if counter is None:
                    counter = _WindowCounter(window_start=now)
                    windows[window_seconds] = counter
                elif now - counter.window_start >= window_seconds:
                    # Ventana expirada, resetear
                    counter.count = 0
                    counter.window_start = now

                counter.count += 1

                if counter.count > max_requests:
                    # Calcular tiempo hasta que expire la ventana más restrictiva
                    retry_after = int(window_seconds - (now - counter.window_start)) + 1
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=(
                            f"Demasiadas peticiones. "
                            f"Intente de nuevo en {retry_after} segundos."
                        ),
                        headers={"Retry-After": str(retry_after)},
                    )

    def reset(self) -> None:
        """Resetea todos los contadores (útil para tests)."""
        with self._lock:
            self._counters.clear()


# Instancia global singleton
auth_rate_limiter = AuthRateLimiter()