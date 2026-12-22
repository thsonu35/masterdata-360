"""Submit / approve / reject endpoint tests.

The repository transition is faked with an in-memory record so the
HTTP contract (200 / 404 / 409 / 422) is tested without a database;
the state machine itself is covered in
test_approval_state_machine.py.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_write_db

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def make_record(status="validated", record_id=1):
    return SimpleNamespace(
        id=record_id,
        processing_status=status,
        reviewed_by=None,
        review_note=None,
        reviewed_at=None,
    )


@pytest.fixture()
def store(monkeypatch):
    """Wire the API to one mutable in-memory record (id 1)."""
    record = make_record()
    monkeypatch.setattr(
        ingestion_api,
        "get_customer_ingestion",
        lambda db, i: record if i == record.id else None,
    )

    def fake_transition(db, ingestion_id, **kwargs):
        if record.processing_status not in kwargs["allowed_from"]:
            return None
        record.processing_status = kwargs["target_status"]
        record.reviewed_by = kwargs["reviewed_by"]
        record.review_note = kwargs["review_note"]
        record.reviewed_at = NOW
        return record

    monkeypatch.setattr(
        ingestion_api, "apply_approval_transition", fake_transition
    )
    return record


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    return TestClient(app)


def test_submit_then_approve_happy_path(client, store):
    response = client.post(
        "/api/v1/ingestion/customers/1/submit-approval",
        json={"reviewed_by": "sonu"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "submit"
    assert body["previous_status"] == "validated"
    assert body["processing_status"] == "pending_approval"

    response = client.post(
        "/api/v1/ingestion/customers/1/approve",
        json={"reviewed_by": "sonu", "note": "checked GSTIN"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["previous_status"] == "pending_approval"
    assert body["processing_status"] == "approved"
    assert body["reviewed_by"] == "sonu"
    assert body["review_note"] == "checked GSTIN"
    assert body["reviewed_at"] is not None


def test_approve_directly_from_duplicate_review(client, store):
    store.processing_status = "duplicate_review"
    response = client.post(
        "/api/v1/ingestion/customers/1/approve",
        json={"reviewed_by": "sonu", "note": "different branch"},
    )
    assert response.status_code == 200
    assert response.json()["processing_status"] == "approved"


def test_reject_requires_reason(client, store):
    response = client.post(
        "/api/v1/ingestion/customers/1/reject",
        json={"reviewed_by": "sonu"},
    )
    assert response.status_code == 422

    response = client.post(
        "/api/v1/ingestion/customers/1/reject",
        json={"reviewed_by": "sonu", "note": "GSTIN belongs to another firm"},
    )
    assert response.status_code == 200
    assert response.json()["processing_status"] == "rejected"


def test_rejected_record_can_be_resubmitted(client, store):
    store.processing_status = "rejected"
    response = client.post(
        "/api/v1/ingestion/customers/1/submit-approval",
        json={"reviewed_by": "sonu", "note": "source fixed the GSTIN"},
    )
    assert response.status_code == 200
    assert response.json()["processing_status"] == "pending_approval"


def test_approved_is_terminal_409(client, store):
    store.processing_status = "approved"
    for path in ("submit-approval", "approve", "reject"):
        response = client.post(
            f"/api/v1/ingestion/customers/1/{path}",
            json={"reviewed_by": "sonu", "note": "again"},
        )
        assert response.status_code == 409, path
        assert "approved" in response.json()["detail"]


def test_missing_record_404(client, store):
    response = client.post(
        "/api/v1/ingestion/customers/999/approve",
        json={"reviewed_by": "sonu"},
    )
    assert response.status_code == 404


def test_reviewed_by_is_required(client, store):
    response = client.post(
        "/api/v1/ingestion/customers/1/approve", json={}
    )
    assert response.status_code == 422


def test_concurrent_change_is_409(client, store, monkeypatch):
    # Read says validated, but the guarded update matches no row.
    monkeypatch.setattr(
        ingestion_api,
        "apply_approval_transition",
        lambda db, i, **kwargs: None,
    )
    response = client.post(
        "/api/v1/ingestion/customers/1/approve",
        json={"reviewed_by": "sonu"},
    )
    assert response.status_code == 409
    assert "concurrently" in response.json()["detail"]
