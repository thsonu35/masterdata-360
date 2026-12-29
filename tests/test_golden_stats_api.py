"""Golden-record stats endpoint tests.

The aggregation is faked at the API module boundary; the SQL is
covered in test_golden_repository.py. The key routing property
pinned here: ``/golden-records/stats`` reaches the stats handler
and is never parsed as a golden-record ID.
"""

import pytest
from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db, get_write_db
from fastapi import FastAPI
from fastapi.testclient import TestClient

STATS = {
    "total": 3,
    "by_customer_type": {"business": 2, "individual": 1},
    "by_city": {"Pune": 2, "Mumbai": 1},
    "by_country": {"India": 3},
    "with_email": 3,
    "with_phone": 2,
    "with_gst_number": 1,
    "multi_source": 1,
    "total_promotions": 5,
}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(ingestion_api, "get_golden_stats", lambda db: dict(STATS))
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_golden_stats_returns_breakdowns_and_coverage(client):
    response = client.get("/api/v1/ingestion/golden-records/stats")
    assert response.status_code == 200
    assert response.json() == STATS


def test_golden_stats_empty_table_is_zeroed(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api,
        "get_golden_stats",
        lambda db: {
            "total": 0,
            "by_customer_type": {},
            "by_city": {},
            "by_country": {},
            "with_email": 0,
            "with_phone": 0,
            "with_gst_number": 0,
            "multi_source": 0,
            "total_promotions": 0,
        },
    )
    response = client.get("/api/v1/ingestion/golden-records/stats")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 0
    assert body["by_city"] == {}
    assert body["total_promotions"] == 0
