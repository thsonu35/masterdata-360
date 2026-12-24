"""Metrics registry rendering and the /metrics endpoint."""

import re

from fastapi.testclient import TestClient

from app import main
from app.core.metrics import MetricsRegistry

client = TestClient(main.app)


def test_registry_renders_prometheus_text():
    registry = MetricsRegistry()
    registry.request_started()
    registry.request_finished("GET", "/ready", 200, 0.05)
    registry.request_started()
    registry.request_finished("GET", "/ready", 200, 0.15)
    registry.request_started()
    registry.request_finished("POST", "/api/v1/ingestion", 201, 0.2)

    text = registry.render()
    assert "# TYPE http_requests_total counter" in text
    assert 'http_requests_total{method="GET",path="/ready",' \
        'status="200"} 2' in text
    assert 'http_requests_total{method="POST",' \
        'path="/api/v1/ingestion",status="201"} 1' in text
    assert 'http_request_duration_seconds_count{method="GET",' \
        'path="/ready"} 2' in text
    assert 'http_request_duration_seconds_sum{method="GET",' \
        'path="/ready"} 0.200000' in text
    assert "http_requests_in_flight 0" in text
    assert "process_uptime_seconds" in text


def test_registry_in_flight_gauge():
    registry = MetricsRegistry()
    registry.request_started()
    registry.request_started()
    assert "http_requests_in_flight 2" in registry.render()
    registry.request_finished("GET", "/", 200, 0.01)
    assert "http_requests_in_flight 1" in registry.render()


def test_registry_escapes_label_values():
    registry = MetricsRegistry()
    registry.request_finished("GET", '/weird"path', 200, 0.01)
    assert 'path="/weird\\"path"' in registry.render()


def _counter(text, method, path, status):
    match = re.search(
        r'http_requests_total\{method="%s",path="%s",status="%s"\} (\d+)'
        % (method, re.escape(path), status),
        text,
    )
    return int(match.group(1)) if match else 0


def test_metrics_endpoint_records_application_traffic():
    before = client.get("/metrics").text
    assert client.get("/health").status_code == 200
    assert client.get("/no-such-route").status_code == 404
    after = client.get("/metrics")

    assert after.status_code == 200
    assert after.headers["content-type"].startswith("text/plain")
    text = after.text
    assert _counter(text, "GET", "/health", "200") == \
        _counter(before, "GET", "/health", "200") + 1
    # Unmatched URLs share one label instead of minting a series
    # per scanned path.
    assert _counter(text, "GET", "unmatched", "404") == \
        _counter(before, "GET", "unmatched", "404") + 1
    assert "/no-such-route" not in text
    # Scraping /metrics does not count itself.
    assert _counter(text, "GET", "/metrics", "200") == 0
