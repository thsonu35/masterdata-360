"""API-key enforcement on the ingestion endpoints."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import ingestion as ingestion_api
from app.core import security
from app.core.errors import register_error_handlers
from app.database.dependencies import get_db, get_write_db

CRM_KEY = "crm-test-key-0123456789abcdef"
ERP_KEY = "erp-test-key-fedcba9876543210"
RAW = f"crm:{CRM_KEY},erp:{ERP_KEY}"

PAYLOAD = {
    "source_system": "crm",
    "source_record_id": "CUST-1",
    "customer": {
        "customer_name": "Priya Sharma",
        "email": "priya@example.com",
        "customer_type": "individual",
    },
}

STATS = {
    "total": 0,
    "by_quality_status": {},
    "by_processing_status": {},
    "by_source_system": {},
}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(security.settings, "API_KEYS", RAW)
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_write_db] = lambda: None
    monkeypatch.setattr(
        ingestion_api, "get_ingestion_stats", lambda db: STATS
    )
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
        ingestion_api, "get_customer_ingestion", lambda db, i: None
    )
    monkeypatch.setattr(
        ingestion_api, "find_duplicates", lambda db, r: []
    )
    return TestClient(app)


def test_missing_key_is_401_with_authenticate_header(client):
    response = client.get("/api/v1/ingestion/stats")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "X-API-Key"
    body = response.json()
    assert body["detail"] == "Missing or invalid API key"
    assert body["error"]["code"] == "unauthorized"


def test_wrong_key_is_indistinguishable_from_missing(client):
    response = client.get(
        "/api/v1/ingestion/stats",
        headers={"X-API-Key": "guessed-key-0123456789abcd"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Missing or invalid API key"


def test_valid_key_can_read(client):
    response = client.get(
        "/api/v1/ingestion/stats", headers={"X-API-Key": CRM_KEY}
    )
    assert response.status_code == 200
    assert response.json()["total"] == 0


def test_key_cannot_write_for_another_source_system(client):
    response = client.post(
        "/api/v1/ingestion/customers",
        json=PAYLOAD,
        headers={"X-API-Key": ERP_KEY},
    )
    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "forbidden"
    assert "crm" in body["detail"]
    # The presented key itself is never echoed back.
    assert ERP_KEY not in response.text


def test_key_can_write_for_its_own_source_system(client):
    response = client.post(
        "/api/v1/ingestion/customers",
        json=PAYLOAD,
        headers={"X-API-Key": CRM_KEY},
    )
    assert response.status_code == 201
    assert response.json()["source_system"] == "crm"


def test_auth_disabled_when_no_keys_configured(client, monkeypatch):
    # Local-development behaviour: no API_KEYS, no header needed.
    # Production refuses to start in this state (see config tests).
    monkeypatch.setattr(security.settings, "API_KEYS", "")
    response = client.get("/api/v1/ingestion/stats")
    assert response.status_code == 200


def test_root_stays_public_when_keys_configured(monkeypatch):
    from app.main import app

    monkeypatch.setattr(security.settings, "API_KEYS", RAW)
    response = TestClient(app).get("/")
    assert response.status_code == 200
