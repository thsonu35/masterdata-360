"""POST /ingestion/customers/bulk endpoint tests."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ingestion as ingestion_api
from app.core.security import require_api_key
from app.database.dependencies import get_write_db
from app.services import bulk
from tests.test_bulk_service import record


@pytest.fixture()
def client(monkeypatch):
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    ids = iter(range(200, 300))
    monkeypatch.setattr(
        bulk, "save_customer_ingestion",
        lambda db, request, validation_result: {
            "created": True,
            "ingestion_id": next(ids),
            "message": "Customer ingestion saved successfully",
        },
    )
    monkeypatch.setattr(
        bulk, "get_customer_ingestion",
        lambda db, i: SimpleNamespace(id=i, raw_payload={}),
    )
    monkeypatch.setattr(bulk, "find_duplicates", lambda db, r: [])
    return TestClient(app)


def test_bulk_endpoint_returns_per_record_results(client):
    response = client.post(
        "/api/v1/ingestion/customers/bulk",
        json={"records": [record("CUST-1"), record("CUST-2", email="bad")]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["created"] == 1
    assert body["rejected"] == 1
    assert body["results"][0]["ingestion_id"] == 200
    assert body["results"][1]["errors"]


def test_bulk_endpoint_rejects_empty_batch(client):
    response = client.post(
        "/api/v1/ingestion/customers/bulk", json={"records": []}
    )
    assert response.status_code == 422


def test_bulk_endpoint_413_when_batch_exceeds_cap(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api.settings, "BULK_INGESTION_MAX_RECORDS", 1
    )
    response = client.post(
        "/api/v1/ingestion/customers/bulk",
        json={"records": [record("CUST-1"), record("CUST-2")]},
    )
    assert response.status_code == 413
    assert "at most 1 records" in response.json()["detail"]


def test_bulk_source_binding_rejects_other_source_records(client):
    # Authenticated as crm: erp records are rejected per record,
    # crm records in the same batch still go through.
    client.app.dependency_overrides[require_api_key] = lambda: "crm"
    response = client.post(
        "/api/v1/ingestion/customers/bulk",
        json={
            "records": [
                record("CUST-1", source="crm"),
                record("ERP-1", source="erp"),
            ]
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 1
    assert body["rejected"] == 1
    rejected = body["results"][1]
    assert rejected["source_system"] == "erp"
    assert rejected["errors"][0]["field"] == "source_system"
