"""Registry minimo de metricas compatible con Prometheus (solo stdlib).

No depende de `prometheus_client`: expone el mismo formato de texto
(version 0.0.4) que scrapea Prometheus. Suficiente para counters, gauges e
histograms de los endpoints y llamadas a la IA.

Uso:
    from app.observability import metrics
    metrics.http_requests_total.inc(method="GET", route="/health", status="200")
    metrics.http_request_duration_seconds.observe(0.012, method="GET", route="/health")
    texto = metrics.render_metrics()
"""

import threading
from collections import defaultdict

_LOCK = threading.Lock()

# Buckets por defecto (segundos) para latencias HTTP / IA.
_DEFAULT_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
)


def _escape_label_value(value: object) -> str:
    text = str(value)
    return (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
    )


def _labels_to_str(labels: dict[str, object]) -> str:
    if not labels:
        return ""
    inner = ",".join(
        f'{key}="{_escape_label_value(value)}"' for key, value in sorted(labels.items())
    )
    return "{" + inner + "}"


def _format_number(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return repr(float(value))


def _normalize_key(labels: dict[str, object]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((k, str(v)) for k, v in labels.items()))


class Counter:
    """Contador monotonicamente creciente, con labels opcionales."""

    def __init__(self, name: str, help_text: str) -> None:
        self.name = name
        self.help = help_text
        self._values: dict[tuple, float] = defaultdict(float)

    def inc(self, amount: float = 1.0, **labels: object) -> None:
        key = _normalize_key(labels)
        with _LOCK:
            self._values[key] += amount

    def render(self) -> str:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} counter"]
        with _LOCK:
            items = list(self._values.items())
        for key, value in items:
            labels = dict(key)
            lines.append(f"{self.name}{_labels_to_str(labels)} {_format_number(value)}")
        return "\n".join(lines)


class Gauge:
    """Valor que puede subir y bajar (ej. requests en curso)."""

    def __init__(self, name: str, help_text: str) -> None:
        self.name = name
        self.help = help_text
        self._values: dict[tuple, float] = defaultdict(float)

    def inc(self, amount: float = 1.0, **labels: object) -> None:
        key = _normalize_key(labels)
        with _LOCK:
            self._values[key] += amount

    def dec(self, amount: float = 1.0, **labels: object) -> None:
        self.inc(-amount, **labels)

    def set(self, value: float, **labels: object) -> None:
        key = _normalize_key(labels)
        with _LOCK:
            self._values[key] = value

    def render(self) -> str:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} gauge"]
        with _LOCK:
            items = list(self._values.items())
        for key, value in items:
            labels = dict(key)
            lines.append(f"{self.name}{_labels_to_str(labels)} {_format_number(value)}")
        return "\n".join(lines)


class Histogram:
    """Histograma con buckets acumulativos (formato Prometheus)."""

    def __init__(
        self,
        name: str,
        help_text: str,
        buckets: tuple[float, ...] = _DEFAULT_BUCKETS,
    ) -> None:
        self.name = name
        self.help = help_text
        self.buckets = buckets
        self._data: dict[tuple, dict] = {}

    def observe(self, value: float, **labels: object) -> None:
        key = _normalize_key(labels)
        with _LOCK:
            data = self._data.get(key)
            if data is None:
                data = {
                    "buckets": {bucket: 0 for bucket in self.buckets},
                    "sum": 0.0,
                    "count": 0,
                }
                self._data[key] = data
            data["sum"] += value
            data["count"] += 1
            for bucket in self.buckets:
                if value <= bucket:
                    data["buckets"][bucket] += 1

    def render(self) -> str:
        lines = [f"# HELP {self.name} {self.help}", f"# TYPE {self.name} histogram"]
        with _LOCK:
            items = list(self._data.items())
        for key, data in items:
            labels = dict(key)
            for bucket in self.buckets:
                bucket_labels = {**labels, "le": _format_number(bucket)}
                lines.append(
                    f"{self.name}_bucket{_labels_to_str(bucket_labels)} "
                    f"{data['buckets'][bucket]}"
                )
            inf_labels = {**labels, "le": "+Inf"}
            lines.append(
                f"{self.name}_bucket{_labels_to_str(inf_labels)} {data['count']}"
            )
            lines.append(f"{self.name}_sum{_labels_to_str(labels)} {_format_number(data['sum'])}")
            lines.append(f"{self.name}_count{_labels_to_str(labels)} {data['count']}")
        return "\n".join(lines)


_REGISTRY: list = []


def _register(metric):
    _REGISTRY.append(metric)
    return metric


# --- Metricas HTTP ---
http_requests_total = _register(
    Counter("http_requests_total", "Total de requests HTTP.")
)
http_request_duration_seconds = _register(
    Histogram(
        "http_request_duration_seconds",
        "Duracion total del request HTTP (incluye el stream completo), en segundos.",
    )
)
http_requests_in_progress = _register(
    Gauge("http_requests_in_progress", "Requests HTTP actualmente en curso.")
)

# --- Metricas de proveedores de IA ---
ai_provider_requests_total = _register(
    Counter("ai_provider_requests_total", "Total de llamadas a proveedores de IA.")
)
ai_provider_duration_seconds = _register(
    Histogram(
        "ai_provider_duration_seconds",
        "Duracion de la llamada al proveedor de IA, en segundos.",
    )
)
ai_stream_chunks_total = _register(
    Counter("ai_stream_chunks_total", "Total de chunks de contenido emitidos por streaming.")
)


def render_metrics() -> str:
    """Renderiza todas las metricas en formato de exposicion de Prometheus."""
    parts = [metric.render() for metric in _REGISTRY]
    return "\n".join(part for part in parts if part) + "\n"
