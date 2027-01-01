"""Bulk promotion endpoint tests.

The batch service is faked at the API module boundary for the
200 contract, like test_golden_api.py fakes single promotion;
the 413 path runs the real service, which rejects an oversized
batch before touching the database. Batch behaviour itself is
covered in test_bulk_promotion_service.py.
"""

from types import SimpleNamespace

import pytest
from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db, get_write_db
from fastapi import FastAPI
from fastapi.testclient import TestClient

URL = "/api/v1/ingestion/customers/promote-bulk"


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


@pytest.fixture()
def calls(monkeypatch):
    recorded = []

    def fake_process(db, ingestion_ids, *, promoted_by, max_records):
        recorded.append(
            {
                "ingestion_ids": ingestion_ids,
                "promoted_by": promoted_by,
                "max_records": max_records,
            }
        )
        return {
            "total": 3,
            "promoted": 1,
            "not_found": 1,
            "not_approved": 1,
            "duplicate": 0,
            "failed": 0,
            "results": [
                {
                    "index": 0,
                    "ingestion_id": 1,
                    "status": "promoted",
                    "processing_status": "approved",
                    "golden_record_id": 10,
                    "golden_key": "email:ops@acme.example",
                    "created": True,
                    "changed_fields": ["city"],
                    "version": 1,
                    "error": None,
                },
                {
                    "index": 1,
                    "ingestion_id": 99,
                    "status": "not_found",
                    "error": "Customer ingestion not found",
                },
                {
                    "index": 2,
                    "ingestion_id": 2,
                    "status": "not_approved",
                    "processing_status": "validated",
                    "error": "cannot promote a record in status 'validated'",
                },
            ],
        }

    monkeypatch.setattr(ingestion_api, "process_bulk_promotion", fake_process)
    return recorded


def test_bulk_promote_returns_summary_and_results(client, calls):
    response = client.post(
        URL,
        json={"ingestion_ids": [1, 99, 2], "promoted_by": "  sonu  "},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert body["promoted"] == 1
    assert body["not_found"] == 1
    assert body["not_approved"] == 1
    assert [r["status"] for r in body["results"]] == [
        "promoted",
        "not_found",
        "not_approved",
    ]
    assert body["results"][0]["golden_record_id"] == 10
    # promoted_by is stripped and the configured cap is passed down.
    assert calls == [
        {
            "ingestion_ids": [1, 99, 2],
            "promoted_by": "sonu",
            "max_records": ingestion_api.settings.BULK_PROMOTION_MAX_RECORDS,
        }
    ]


def test_oversized_batch_is_413(client, monkeypatch):
    monkeypatch.setattr(ingestion_api.settings, "BULK_PROMOTION_MAX_RECORDS", 1)
    response = client.post(
        URL,
        json={"ingestion_ids": [1, 2], "promoted_by": "sonu"},
    )
    assert response.status_code == 413
    assert "at most 1 records" in response.json()["detail"]


@pytest.mark.parametrize(
    "payload",
    [
        {"ingestion_ids": [], "promoted_by": "sonu"},
        {"ingestion_ids": [0], "promoted_by": "sonu"},
        {"ingestion_ids": [-3], "promoted_by": "sonu"},
        {"ingestion_ids": [1]},
        {"promoted_by": "sonu"},
    ],
)
def test_invalid_batch_is_422(client, calls, payload):
    response = client.post(URL, json=payload)
    assert response.status_code == 422
    assert calls == []


def test_single_promote_route_still_resolves(client, monkeypatch):
    """The literal promote-bulk segment must not shadow /{id}/promote."""
    monkeypatch.setattr(
        ingestion_api,
        "get_customer_ingestion",
        lambda db, i: SimpleNamespace(id=i, processing_status="approved"),
    )
    monkeypatch.setattr(
        ingestion_api,
        "promote_ingestion",
        lambda db, record, promoted_by: {
            "golden_record": SimpleNamespace(id=10, version=1),
            "created": True,
            "changed_fields": [],
            "golden_key": "email:ops@acme.example",
        },
    )
    response = client.post(
        "/api/v1/ingestion/customers/1/promote",
        json={"promoted_by": "sonu"},
    )
    assert response.status_code == 200
    assert response.json()["golden_record_id"] == 10
