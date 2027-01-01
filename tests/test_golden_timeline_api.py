"""Timeline endpoint tests, repository faked at the API boundary."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db, get_write_db
from fastapi import FastAPI
from fastapi.testclient import TestClient

T0 = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
URL = "/api/v1/ingestion/golden-records/10/timeline"


def make_ingestion(record_id, hours):
    return SimpleNamespace(
        id=record_id,
        source_system="crm",
        source_record_id=f"C-{record_id}",
        processing_status="approved",
        quality_status="passed",
        reviewed_by="sonu",
        review_note="ok",
        received_at=T0 + timedelta(hours=hours),
        reviewed_at=T0 + timedelta(hours=hours + 1),
    )


def make_golden():
    return SimpleNamespace(
        id=10,
        golden_key="email:ops@acme.example",
        customer_name="Acme Traders",
        email="ops@acme.example",
        phone=None,
        city="Pune",
        country="India",
        gst_number=None,
        customer_type="business",
        source_ingestion_ids=[1, 2, 99],
        field_sources={"customer_name": 1, "city": 2},
        version=2,
        promoted_by="sonu",
        created_at=T0 + timedelta(hours=5),
        updated_at=T0 + timedelta(hours=9),
    )


@pytest.fixture()
def client(monkeypatch):
    golden = make_golden()
    monkeypatch.setattr(
        ingestion_api,
        "get_golden_record",
        lambda db, i: golden if i == golden.id else None,
    )
    monkeypatch.setattr(
        ingestion_api,
        "get_customer_ingestions_by_ids",
        lambda db, ids: [make_ingestion(1, 0), make_ingestion(2, 3)],
    )
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_timeline_returns_sources_events_and_counts(client):
    response = client.get(URL)
    assert response.status_code == 200
    body = response.json()
    assert body["golden_record"]["id"] == 10
    assert body["source_count"] == 3
    assert body["missing_source_count"] == 1
    assert [s["ingestion_id"] for s in body["sources"]] == [1, 2, 99]
    assert body["sources"][0]["supplied_fields"] == ["customer_name"]
    assert body["sources"][2]["found"] is False
    event_types = [e["event_type"] for e in body["events"]]
    assert event_types[0] == "ingestion_received"
    assert "golden_created" in event_types
    assert event_types[-1] == "golden_updated"


def test_timeline_unknown_golden_record_is_404(client):
    response = client.get("/api/v1/ingestion/golden-records/404/timeline")
    assert response.status_code == 404


def test_timeline_route_is_not_shadowed_by_detail_route(client):
    # /golden-records/{id} exists too; the timeline suffix must win.
    assert client.get(URL).status_code == 200
    assert client.get("/api/v1/ingestion/golden-records/10").status_code == 200
