"""Promotion endpoint tests, plus service-level idempotency.

The HTTP contract (200 / 404 / 409 / 422) is tested with the
promotion service faked at the API module boundary, like
test_approval_api.py fakes the repository transition. The
survivorship rules themselves are covered in test_golden_rules.py;
the last tests here run the real promotion service against a faked
repository to prove re-promotion does not duplicate lineage.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db, get_write_db
from app.services import promotion as promotion_service
from app.services.golden import PromotionNotAllowedError
from fastapi import FastAPI
from fastapi.testclient import TestClient

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)

CUSTOMER = {
    "customer_name": "Acme Traders",
    "email": "ops@acme.example",
    "phone": "9876543210",
    "city": "Pune",
    "country": "India",
    "gst_number": None,
    "customer_type": "business",
}


def make_ingestion(status="approved", record_id=1, customer=None):
    return SimpleNamespace(
        id=record_id,
        source_system="crm",
        source_record_id=f"C-{record_id}",
        processing_status=status,
        raw_payload={"customer": dict(customer or CUSTOMER)},
    )


def make_golden_record(record_id=10):
    return SimpleNamespace(
        id=record_id,
        golden_key="email:ops@acme.example",
        source_ingestion_ids=[1],
        field_sources={"customer_name": 1, "email": 1, "city": 1},
        version=1,
        promoted_by="sonu",
        created_at=NOW,
        updated_at=NOW,
        **CUSTOMER,
    )


@pytest.fixture()
def store(monkeypatch):
    """Wire the API to one in-memory ingestion (id 1) and golden record."""
    ingestion = make_ingestion()
    golden = make_golden_record()
    calls = []
    monkeypatch.setattr(
        ingestion_api,
        "get_customer_ingestion",
        lambda db, i: ingestion if i == ingestion.id else None,
    )
    monkeypatch.setattr(
        ingestion_api,
        "get_golden_record",
        lambda db, i: golden if i == golden.id else None,
    )

    def fake_promote(db, record, promoted_by):
        calls.append(promoted_by)
        if record.processing_status != "approved":
            raise PromotionNotAllowedError(record.processing_status)
        return {
            "golden_record": golden,
            "created": True,
            "changed_fields": ["city", "customer_name", "email"],
            "golden_key": golden.golden_key,
        }

    monkeypatch.setattr(ingestion_api, "promote_ingestion", fake_promote)
    return SimpleNamespace(ingestion=ingestion, golden=golden, calls=calls)


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_promote_approved_record(client, store):
    response = client.post(
        "/api/v1/ingestion/customers/1/promote",
        json={"promoted_by": "sonu"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "ingestion_id": 1,
        "golden_record_id": 10,
        "golden_key": "email:ops@acme.example",
        "created": True,
        "changed_fields": ["city", "customer_name", "email"],
        "version": 1,
    }
    assert store.calls == ["sonu"]


def test_promoted_by_is_stripped(client, store):
    response = client.post(
        "/api/v1/ingestion/customers/1/promote",
        json={"promoted_by": "  sonu  "},
    )
    assert response.status_code == 200
    assert store.calls == ["sonu"]


@pytest.mark.parametrize("status", ["validated", "pending_approval", "rejected"])
def test_promote_non_approved_record_is_409(client, store, status):
    store.ingestion.processing_status = status
    response = client.post(
        "/api/v1/ingestion/customers/1/promote",
        json={"promoted_by": "sonu"},
    )
    assert response.status_code == 409
    assert status in response.json()["detail"]


def test_promote_missing_record_is_404(client, store):
    response = client.post(
        "/api/v1/ingestion/customers/999/promote",
        json={"promoted_by": "sonu"},
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "payload",
    [{}, {"promoted_by": "x"}, {"promoted_by": "   "}, {"promoted_by": "a" * 101}],
)
def test_promoted_by_validation_is_422(client, store, payload):
    response = client.post("/api/v1/ingestion/customers/1/promote", json=payload)
    assert response.status_code == 422
    assert store.calls == []


def test_get_golden_record(client, store):
    response = client.get("/api/v1/ingestion/golden-records/10")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 10
    assert body["golden_key"] == "email:ops@acme.example"
    assert body["customer_name"] == "Acme Traders"
    assert body["city"] == "Pune"
    assert body["source_ingestion_ids"] == [1]
    assert body["field_sources"]["email"] == 1
    assert body["version"] == 1
    assert body["promoted_by"] == "sonu"
    assert body["created_at"] is not None
    assert body["updated_at"] is not None


def test_get_missing_golden_record_is_404(client, store):
    response = client.get("/api/v1/ingestion/golden-records/999")
    assert response.status_code == 404


# --- service-level: real promotion service, faked repository --------


@pytest.fixture()
def golden_store(monkeypatch):
    """In-memory golden repository honouring the real one's contract.

    Lineage appends only when absent and version increments on
    update, mirroring app/repositories/golden.py, so the service
    behaviour on re-promotion is what is under test.
    """
    records = {}

    def fake_get_by_key(db, golden_key):
        return records.get(golden_key)

    def fake_upsert(db, *, golden_key, values, field_sources, ingestion_id, promoted_by):
        existing = records.get(golden_key)
        if existing is None:
            record = SimpleNamespace(
                id=len(records) + 1,
                golden_key=golden_key,
                source_ingestion_ids=[ingestion_id],
                field_sources=dict(field_sources),
                version=1,
                promoted_by=promoted_by,
                created_at=NOW,
                updated_at=NOW,
                **values,
            )
            records[golden_key] = record
            return record, True
        for field, value in values.items():
            setattr(existing, field, value)
        existing.field_sources = dict(field_sources)
        if ingestion_id not in existing.source_ingestion_ids:
            existing.source_ingestion_ids.append(ingestion_id)
        existing.version += 1
        existing.promoted_by = promoted_by
        return existing, False

    monkeypatch.setattr(promotion_service, "get_golden_by_key", fake_get_by_key)
    monkeypatch.setattr(promotion_service, "upsert_golden_record", fake_upsert)
    return records


def test_repromoting_same_ingestion_does_not_duplicate_lineage(golden_store):
    ingestion = make_ingestion()
    first = promotion_service.promote_ingestion(None, ingestion, promoted_by="sonu")
    assert first["created"] is True
    assert first["golden_key"] == "email:ops@acme.example"
    assert first["golden_record"].source_ingestion_ids == [1]
    assert first["golden_record"].version == 1

    second = promotion_service.promote_ingestion(None, ingestion, promoted_by="sonu")
    assert second["created"] is False
    assert second["changed_fields"] == []
    assert second["golden_record"].id == first["golden_record"].id
    assert second["golden_record"].source_ingestion_ids == [1]
    assert len(golden_store) == 1


def test_promoting_second_record_merges_and_extends_lineage(golden_store):
    promotion_service.promote_ingestion(None, make_ingestion(), promoted_by="sonu")
    moved = make_ingestion(record_id=2, customer={**CUSTOMER, "city": "Mumbai", "phone": None})
    result = promotion_service.promote_ingestion(None, moved, promoted_by="steward")

    record = result["golden_record"]
    assert result["created"] is False
    assert result["changed_fields"] == ["city"]
    assert record.city == "Mumbai"
    # Empty incoming phone never erases the known one.
    assert record.phone == "9876543210"
    assert record.source_ingestion_ids == [1, 2]
    assert record.field_sources["city"] == 2
    assert record.field_sources["phone"] == 1
    assert record.version == 2


def test_service_refuses_non_approved_record(golden_store):
    with pytest.raises(PromotionNotAllowedError) as excinfo:
        promotion_service.promote_ingestion(
            None, make_ingestion(status="validated"), promoted_by="sonu"
        )
    assert "validated" in str(excinfo.value)
    assert golden_store == {}
