"""GET /health (liveness) and GET /ready (readiness) endpoints."""

from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app)


def test_health_is_liveness_only(monkeypatch):
    # Liveness must not touch dependencies: even a readiness probe
    # that explodes cannot make /health fail, or a database outage
    # would restart-loop the API.
    def explode(engine):
        raise AssertionError("liveness probed a dependency")

    monkeypatch.setattr(main, "readiness", explode)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_returns_200_with_component_report(monkeypatch):
    report = {
        "status": "ready",
        "checks": {"database": {"status": "up", "latency_ms": 1.5}},
    }
    monkeypatch.setattr(main, "readiness", lambda engine: (True, report))
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == report


def test_ready_returns_503_when_database_down(monkeypatch):
    report = {
        "status": "not_ready",
        "checks": {
            "database": {
                "status": "down",
                "latency_ms": 2.0,
                "error": "OperationalError",
            }
        },
    }
    monkeypatch.setattr(main, "readiness", lambda engine: (False, report))
    response = client.get("/ready")
    # 503 is the point: orchestrators gate traffic on the status
    # code, which the old always-200 /health never let them do.
    assert response.status_code == 503
    assert response.json() == report
