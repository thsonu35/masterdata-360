"""GET /ingestion/customers/{id}/duplicates endpoint tests."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def make_record(record_id=1):
    return SimpleNamespace(
        id=record_id,
        source_system="crm",
        source_record_id=f"CUST-{record_id}",
        raw_payload={"customer": {"email": "priya@example.com"}},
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


def test_duplicates_endpoint_returns_scored_matches(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api, "get_customer_ingestion", lambda db, i: make_record(i)
    )
    monkeypatch.setattr(
        ingestion_api,
        "find_duplicates",
        lambda db, record: [
            {
                "ingestion_id": 9,
                "source_system": "erp",
                "source_record_id": "ERP-9",
                "score": 60,
                "classification": "probable",
                "matched_fields": ["email", "phone"],
            },
            {
                "ingestion_id": 12,
                "source_system": "web",
                "source_record_id": "WEB-12",
                "score": 30,
                "classification": "possible",
                "matched_fields": ["email"],
            },
        ],
    )
    response = client.get("/api/v1/ingestion/customers/1/duplicates")
    assert response.status_code == 200
    body = response.json()
    assert body["ingestion_id"] == 1
    assert [d["ingestion_id"] for d in body["duplicates"]] == [9, 12]
    assert body["duplicates"][0]["classification"] == "probable"
    assert body["duplicates"][0]["matched_fields"] == ["email", "phone"]


def test_duplicates_endpoint_empty_when_no_matches(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api, "get_customer_ingestion", lambda db, i: make_record(i)
    )
    monkeypatch.setattr(ingestion_api, "find_duplicates", lambda db, r: [])
    response = client.get("/api/v1/ingestion/customers/1/duplicates")
    assert response.status_code == 200
    assert response.json() == {"ingestion_id": 1, "duplicates": []}


def test_duplicates_endpoint_404_for_missing_record(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api, "get_customer_ingestion", lambda db, i: None
    )
    response = client.get("/api/v1/ingestion/customers/999/duplicates")
    assert response.status_code == 404
    assert response.json()["detail"] == "Customer ingestion not found"
