"""Probable duplicates are flagged duplicate_review at ingestion."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_write_db

PAYLOAD = {
    "source_system": "crm",
    "source_record_id": "CUST-1",
    "customer": {
        "customer_name": "Priya Sharma",
        "email": "priya@example.com",
        "phone": "+91 98765 43210",
        "city": "Pune",
        "country": "India",
        "customer_type": "individual",
    },
}

PROBABLE = {
    "ingestion_id": 9,
    "source_system": "erp",
    "source_record_id": "ERP-9",
    "score": 60,
    "classification": "probable",
    "matched_fields": ["email", "phone"],
}
POSSIBLE = {**PROBABLE, "score": 30, "classification": "possible"}


@pytest.fixture()
def client(monkeypatch):
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    monkeypatch.setattr(
        ingestion_api,
        "save_customer_ingestion",
        lambda db, request, validation_result: {
            "created": True,
            "ingestion_id": 42,
            "message": "Customer ingestion saved successfully",
        },
    )
    monkeypatch.setattr(
        ingestion_api,
        "get_customer_ingestion",
        lambda db, i: SimpleNamespace(id=i, raw_payload=PAYLOAD),
    )
    return TestClient(app)


def test_probable_duplicate_moves_record_to_duplicate_review(
    client, monkeypatch
):
    monkeypatch.setattr(
        ingestion_api, "find_duplicates", lambda db, r: [PROBABLE]
    )
    flagged = {}
    monkeypatch.setattr(
        ingestion_api,
        "set_processing_status",
        lambda db, i, s: flagged.update(id=i, status=s),
    )
    response = client.post("/api/v1/ingestion/customers", json=PAYLOAD)
    assert response.status_code == 201
    body = response.json()
    assert body["processing_status"] == "duplicate_review"
    assert body["duplicates"][0]["ingestion_id"] == 9
    assert flagged == {"id": 42, "status": "duplicate_review"}


def test_possible_duplicate_is_reported_but_not_flagged(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api, "find_duplicates", lambda db, r: [POSSIBLE]
    )

    def _fail(db, i, s):  # pragma: no cover - must not be called
        raise AssertionError("possible matches must not change status")

    monkeypatch.setattr(ingestion_api, "set_processing_status", _fail)
    response = client.post("/api/v1/ingestion/customers", json=PAYLOAD)
    assert response.status_code == 201
    body = response.json()
    assert body["processing_status"] == "validated"
    assert body["duplicates"][0]["classification"] == "possible"


def test_no_duplicates_keeps_validated_status(client, monkeypatch):
    monkeypatch.setattr(ingestion_api, "find_duplicates", lambda db, r: [])
    response = client.post("/api/v1/ingestion/customers", json=PAYLOAD)
    assert response.status_code == 201
    body = response.json()
    assert body["processing_status"] == "validated"
    assert body["duplicates"] == []
