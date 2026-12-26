"""Bulk ingestion service: per-record outcomes, never all-or-nothing."""

from types import SimpleNamespace

import pytest

from app.services import bulk


def record(record_id="CUST-1", source="crm", **customer):
    payload = {
        "customer_name": "Priya Sharma",
        "email": "priya@example.com",
        "phone": "+91 98765 43210",
        "city": "Pune",
        "country": "India",
        "customer_type": "individual",
    }
    payload.update(customer)
    return {
        "source_system": source,
        "source_record_id": record_id,
        "customer": payload,
    }


@pytest.fixture()
def saved(monkeypatch):
    """Fake persistence: sequential ids, known ids already exist."""
    state = {"next_id": 100, "seen": {}}

    def fake_save(db, request, validation_result):
        key = (request.source_system, request.source_record_id)
        if key in state["seen"]:
            return {
                "created": False,
                "ingestion_id": state["seen"][key],
                "message": "Source record already exists",
            }
        state["next_id"] += 1
        state["seen"][key] = state["next_id"]
        return {
            "created": True,
            "ingestion_id": state["next_id"],
            "message": "Customer ingestion saved successfully",
        }

    monkeypatch.setattr(bulk, "save_customer_ingestion", fake_save)
    monkeypatch.setattr(
        bulk, "get_customer_ingestion",
        lambda db, i: SimpleNamespace(id=i, raw_payload={}),
    )
    monkeypatch.setattr(bulk, "find_duplicates", lambda db, r: [])
    return state


def test_all_valid_records_are_created_with_summary(saved):
    out = bulk.process_bulk_ingestion(
        None, [record("CUST-1"), record("CUST-2")], max_records=100
    )
    assert out["total"] == 2
    assert out["created"] == 2
    assert [r["index"] for r in out["results"]] == [0, 1]
    assert all(r["status"] == "created" for r in out["results"])
    assert out["results"][0]["quality_status"] == "passed"


def test_one_malformed_record_does_not_block_the_batch(saved):
    bad = record("CUST-2", email="not-an-email")
    out = bulk.process_bulk_ingestion(
        None, [record("CUST-1"), bad, record("CUST-3")],
        max_records=100,
    )
    assert out["created"] == 2
    assert out["rejected"] == 1
    rejected = out["results"][1]
    assert rejected["status"] == "rejected"
    assert rejected["source_record_id"] == "CUST-2"
    assert any(
        e["field"] == "customer.email" for e in rejected["errors"]
    )


def test_non_object_record_is_rejected_with_errors(saved):
    out = bulk.process_bulk_ingestion(None, [42], max_records=100)
    assert out["rejected"] == 1
    assert out["results"][0]["errors"]


def test_oversized_batch_is_rejected_before_any_write(saved):
    with pytest.raises(bulk.BulkTooLargeError) as excinfo:
        bulk.process_bulk_ingestion(
            None, [record("CUST-1"), record("CUST-2")], max_records=1
        )
    assert excinfo.value.received == 2
    assert excinfo.value.maximum == 1
    assert saved["seen"] == {}


def test_warnings_are_reported_per_record(saved):
    sparse = record("CUST-9", email=None, phone=None)
    out = bulk.process_bulk_ingestion(None, [sparse], max_records=100)
    result = out["results"][0]
    assert result["status"] == "created"
    assert result["quality_status"] == "warning"
    assert {w["field"] for w in result["warnings"]} >= {"email", "phone"}
