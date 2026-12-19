from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def make_record(record_id=1):
    return SimpleNamespace(
        id=record_id,
        source_system="crm",
        source_record_id=f"CUST-{record_id}",
        raw_payload={"source_system": "crm"},
        quality_status="passed",
        processing_status="validated",
        validation_warnings=[],
        received_at=NOW,
        processed_at=None,
        created_at=NOW,
        updated_at=NOW,
    )


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_get_ingestion_by_id(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api, "get_customer_ingestion", lambda db, i: make_record(i)
    )
    response = client.get("/api/v1/ingestion/customers/7")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 7
    assert body["source_record_id"] == "CUST-7"
    assert body["quality_status"] == "passed"


def test_get_missing_ingestion_returns_404(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api, "get_customer_ingestion", lambda db, i: None
    )
    response = client.get("/api/v1/ingestion/customers/999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Customer ingestion not found"


def test_list_ingestions_pagination(client, monkeypatch):
    seen = {}

    def fake_list(db, limit, offset, **filters):
        seen.update(limit=limit, offset=offset, **filters)
        return [make_record(3), make_record(2)], 5

    monkeypatch.setattr(ingestion_api, "list_customer_ingestions", fake_list)
    response = client.get(
        "/api/v1/ingestion/customers", params={"limit": 2, "offset": 2}
    )
    assert response.status_code == 200
    body = response.json()
    assert seen == {
        "limit": 2,
        "offset": 2,
        "source_system": None,
        "quality_status": None,
        "processing_status": None,
    }
    assert body["total"] == 5
    assert body["limit"] == 2
    assert body["offset"] == 2
    assert [item["id"] for item in body["items"]] == [3, 2]


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_list_ingestions_rejects_invalid_pagination(client, params):
    response = client.get("/api/v1/ingestion/customers", params=params)
    assert response.status_code == 422
