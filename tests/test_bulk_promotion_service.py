"""Bulk promotion service tests.

The repository lookup and the single-record promotion are faked
at the service module boundary, like test_bulk_service.py fakes
its repository calls: what is under test here is the batch
behaviour -- per-record outcomes, duplicate IDs, failure
isolation and the summary counts -- not survivorship itself.
"""

from types import SimpleNamespace

import pytest
from app.services import bulk_promotion
from app.services.golden import PromotionNotAllowedError
from sqlalchemy.exc import SQLAlchemyError


class FakeSession:
    def __init__(self):
        self.rollbacks = 0

    def rollback(self):
        self.rollbacks += 1


def make_ingestion(record_id, status="approved"):
    return SimpleNamespace(id=record_id, processing_status=status)


@pytest.fixture()
def store(monkeypatch):
    """Three ingestions: 1 approved, 2 still validated, 3 approved."""
    ingestions = {
        1: make_ingestion(1),
        2: make_ingestion(2, status="validated"),
        3: make_ingestion(3),
    }
    promoted = []

    def fake_get(db, ingestion_id):
        return ingestions.get(ingestion_id)

    def fake_promote(db, ingestion, promoted_by):
        if ingestion.processing_status != "approved":
            raise PromotionNotAllowedError(ingestion.processing_status)
        promoted.append((ingestion.id, promoted_by))
        return {
            "golden_record": SimpleNamespace(id=100 + ingestion.id, version=1),
            "created": True,
            "changed_fields": ["customer_name"],
            "golden_key": f"email:customer{ingestion.id}@example.com",
        }

    monkeypatch.setattr(bulk_promotion, "get_customer_ingestion", fake_get)
    monkeypatch.setattr(bulk_promotion, "promote_ingestion", fake_promote)
    return SimpleNamespace(ingestions=ingestions, promoted=promoted)


def run(ids, max_records=100):
    return bulk_promotion.process_bulk_promotion(
        FakeSession(), ids, promoted_by="sonu", max_records=max_records
    )


def test_promotes_every_approved_record(store):
    summary = run([1, 3])
    assert summary["total"] == 2
    assert summary["promoted"] == 2
    assert [r["status"] for r in summary["results"]] == ["promoted", "promoted"]
    first = summary["results"][0]
    assert first["index"] == 0
    assert first["ingestion_id"] == 1
    assert first["golden_record_id"] == 101
    assert first["golden_key"] == "email:customer1@example.com"
    assert first["created"] is True
    assert first["changed_fields"] == ["customer_name"]
    assert first["version"] == 1
    assert store.promoted == [(1, "sonu"), (3, "sonu")]


def test_missing_and_unapproved_records_do_not_block_the_batch(store):
    summary = run([99, 2, 1])
    assert [r["status"] for r in summary["results"]] == [
        "not_found",
        "not_approved",
        "promoted",
    ]
    assert summary["not_found"] == 1
    assert summary["not_approved"] == 1
    assert summary["promoted"] == 1
    not_approved = summary["results"][1]
    assert not_approved["processing_status"] == "validated"
    assert "only 'approved' records" in not_approved["error"]
    assert summary["results"][0]["error"] == "Customer ingestion not found"
    # Only the approved record was actually promoted.
    assert store.promoted == [(1, "sonu")]


def test_duplicate_id_in_batch_is_promoted_only_once(store):
    summary = run([1, 1, 3])
    assert [r["status"] for r in summary["results"]] == [
        "promoted",
        "duplicate",
        "promoted",
    ]
    assert summary["duplicate"] == 1
    assert "more than once" in summary["results"][1]["error"]
    assert store.promoted == [(1, "sonu"), (3, "sonu")]


def test_database_failure_is_isolated_and_rolled_back(store, monkeypatch):
    real_promote = bulk_promotion.promote_ingestion

    def flaky_promote(db, ingestion, promoted_by):
        if ingestion.id == 1:
            raise SQLAlchemyError("boom")
        return real_promote(db, ingestion, promoted_by)

    monkeypatch.setattr(bulk_promotion, "promote_ingestion", flaky_promote)
    db = FakeSession()
    summary = bulk_promotion.process_bulk_promotion(db, [1, 3], promoted_by="sonu", max_records=100)
    assert [r["status"] for r in summary["results"]] == ["failed", "promoted"]
    assert summary["failed"] == 1
    assert summary["results"][0]["error"] == "Database operation failed"
    assert db.rollbacks == 1


def test_counts_always_add_up_to_total(store):
    summary = run([1, 2, 99, 1])
    counted = (
        summary["promoted"]
        + summary["not_found"]
        + summary["not_approved"]
        + summary["duplicate"]
        + summary["failed"]
    )
    assert counted == summary["total"] == len(summary["results"]) == 4


def test_oversized_batch_is_rejected_before_any_promotion(store):
    with pytest.raises(bulk_promotion.BulkPromotionTooLargeError) as excinfo:
        run([1, 3], max_records=1)
    assert excinfo.value.received == 2
    assert excinfo.value.maximum == 1
    assert store.promoted == []
