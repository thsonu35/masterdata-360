# Observability: health, readiness and metrics

Three public endpoints (no API key) for orchestrators and
monitoring. They expose status and aggregate counts only — never
payloads, source-system names or connection details.

## Liveness: `GET /health`

```json
{"status": "ok"}
```

The process is up and answering. Deliberately dependency-free: if
liveness fails, the orchestrator restarts the container, and
restarting the API cannot fix a database outage. A liveness probe
that checked the database would turn a database outage into a
restart loop.

## Readiness: `GET /ready`

Probes each dependency (currently the database, with a `SELECT 1`)
and reports per component:

```json
{
  "status": "ready",
  "checks": {"database": {"status": "up", "latency_ms": 1.42}}
}
```

Returns **503** with `"status": "not_ready"` when a dependency is
down, so load balancers and container healthchecks can gate traffic
on the status code. The error field, when present, is only the
exception class name — connection details are never leaked.

The Docker and Compose healthchecks probe `/ready` (not `/health`)
so a container that has lost its database shows as unhealthy,
matching the behaviour the old combined `/health` endpoint intended
— except the old endpoint returned 200 even when the database was
unreachable.

## Metrics: `GET /metrics`

Prometheus text exposition format, served from an in-process
registry (`app/core/metrics.py`, no extra dependency):

| Metric | Type | Labels |
| --- | --- | --- |
| `http_requests_total` | counter | `method`, `path` (route template), `status` |
| `http_request_duration_seconds` | summary (`_sum`/`_count`) | `method`, `path` |
| `http_requests_in_flight` | gauge | — |
| `process_uptime_seconds` | gauge | — |

Notes:

- `path` is the route template (e.g.
  `/api/v1/ingestion/{ingestion_id}`), never the concrete URL, so
  record IDs cannot explode series cardinality. Unmatched URLs share
  the single label `unmatched`.
- Scrapes of `/metrics` itself are not counted.
- Counters are per process and reset on restart; `rate()` handles
  resets. With multiple uvicorn workers, scrape each worker or
  aggregate with `sum by (method, path, status)`.
- Example scrape config:

```yaml
scrape_configs:
  - job_name: masterdata-360
    static_configs:
      - targets: ["api:8000"]
```

Structured JSON access logs with `request_id` (see
`app/core/middleware.py`) complement these metrics for per-request
debugging.
