"""Observabilidad: request-id, logging estructurado y metricas Prometheus.

Implementado solo con la stdlib para no agregar dependencias al runtime:
- `context`: request-id por request (contextvar).
- `logging_config`: formatter JSON/plain que incluye el request-id.
- `metrics`: registry minimo compatible con el formato de exposicion de
  Prometheus (counters, gauges, histograms).
- `middleware`: middleware ASGI puro (mide la duracion real del stream, no
  solo la de los headers).
"""
