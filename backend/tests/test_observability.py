"""Tests de observabilidad: health/ready, request-id, logging estructurado,
metricas y duracion real del stream en el middleware ASGI."""

import asyncio
import json
import logging

from app.ai.base_provider import StreamChunk
from app.observability.logging_config import JsonFormatter
from conftest import FakeProvider


# --- Health / Readiness ---


async def test_health_liveness_no_db(client):
    """/health es liveness: responde ok sin tocar la DB."""
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_ready_200_con_db(client, engine, monkeypatch):
    """/ready devuelve 200 cuando la DB responde."""
    import app.main as main_module

    monkeypatch.setattr(main_module, "engine", engine)
    resp = await client.get("/ready")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "database": "connected"}


async def test_ready_503_sin_db(client, monkeypatch):
    """/ready devuelve 503 cuando la DB no responde."""
    import app.main as main_module

    class _DownEngine:
        def connect(self):
            raise RuntimeError("db down")

    monkeypatch.setattr(main_module, "engine", _DownEngine())
    resp = await client.get("/ready")
    assert resp.status_code == 503


# --- Request-ID ---


async def test_request_id_generado(client):
    """Si el cliente no manda X-Request-ID, se genera uno."""
    resp = await client.get("/health")
    request_id = resp.headers.get("x-request-id")
    assert request_id
    assert len(request_id) >= 16


async def test_request_id_propagado(client):
    """Si el cliente manda X-Request-ID, se respeta y se devuelve igual."""
    resp = await client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert resp.headers["x-request-id"] == "abc-123"


async def test_request_ids_unicos_por_request(client):
    """Cada request sin header recibe un id distinto."""
    r1 = await client.get("/health")
    r2 = await client.get("/health")
    assert r1.headers["x-request-id"] != r2.headers["x-request-id"]


# --- Logging estructurado ---


async def test_log_de_request_incluye_duracion_y_request_id(client, caplog):
    """El middleware loguea metodo/ruta/status, duracion y request-id."""
    caplog.set_level(logging.INFO)
    resp = await client.get("/health", headers={"X-Request-ID": "log-test-1"})
    assert resp.status_code == 200

    records = [
        r for r in caplog.records if getattr(r, "event", None) == "http_request"
    ]
    assert records, "No se emitio el log de http_request"
    record = records[-1]
    assert record.request_id == "log-test-1"
    assert record.method == "GET"
    assert record.status == 200
    assert record.duration_ms >= 0


def test_json_formatter_emite_json_valido():
    """El JsonFormatter produce una linea JSON con los campos esperados."""
    record = logging.LogRecord(
        name="app.test", level=logging.INFO, pathname=__file__, lineno=1,
        msg="hola", args=None, exc_info=None,
    )
    record.request_id = "rid-1"
    record.method = "GET"
    record.path = "/health"
    record.status = 200
    record.duration_ms = 1.5

    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "hola"
    assert payload["level"] == "INFO"
    assert payload["request_id"] == "rid-1"
    assert payload["method"] == "GET"
    assert payload["status"] == 200


async def test_duracion_del_log_incluye_todo_el_stream(
    client, auth_headers, conversation, fake_provider, caplog
):
    """La duracion medida es la del stream completo, no solo la de los headers.

    Con BaseHTTPMiddleware el log salia apenas se enviaban los headers; con el
    middleware ASGI puro espera el ultimo chunk. Un provider que duerme 100ms
    entre tokens debe reflejarse en duration_ms.
    """
    caplog.set_level(logging.INFO)

    class SlowProvider(FakeProvider):
        async def astream(self, messages):
            yield "hola"
            await asyncio.sleep(0.1)
            yield " mundo"
            yield StreamChunk(content="", is_final=True)

    fake_provider(SlowProvider())

    resp = await client.post(
        f"/v1/conversations/{conversation.id}/messages/stream",
        json={"content": "stream lento"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    await resp.aread()

    records = [
        r
        for r in caplog.records
        if getattr(r, "event", None) == "http_request"
        and str(getattr(r, "path", "")).endswith("/messages/stream")
    ]
    assert records, "No se logueo el request de streaming"
    assert records[-1].duration_ms >= 80


# --- Metricas ---


async def test_metrics_expone_metricas_http(client):
    """/metrics expone el formato Prometheus con las metricas HTTP."""
    await client.get("/health")
    resp = await client.get("/metrics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    body = resp.text
    assert "# TYPE http_requests_total counter" in body
    assert "http_requests_total{" in body
    assert "# TYPE http_request_duration_seconds histogram" in body
    assert "http_request_duration_seconds_bucket{" in body
    assert "http_requests_in_progress" in body


async def test_metrics_no_cuenta_requests_en_curso_en_negativo(client):
    """El gauge de requests en curso no queda negativo tras varias requests."""
    for _ in range(3):
        await client.get("/health")
    resp = await client.get("/metrics")
    for line in resp.text.splitlines():
        if line.startswith("http_requests_in_progress "):
            assert float(line.split()[-1]) >= 0
