"""Bulk edge cases: resends, duplicate flagging, database failures."""

from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.services import bulk
from tests.test_bulk_service import record, saved  # noqa: F401  (fixture)

PROBABLE = {
    "ingestion_id": 9,
    "source_system": "erp",
    "source_record_id": "ERP-9",
    "score": 60,
    "classification": "probable",
    "matched_fields": ["email", "phone"],
}


def test_same_record_twice_in_one_batch_is_already_exists(saved):
    out = bulk.process_bulk_ingestion(
        None, [record("CUST-1"), record("CUST-1")], max_records=100
    )
    assert [r["status"] for r in out["results"]] == [
        "created", "already_exists",
    ]
    assert (
        out["results"][0]["ingestion_id"]
        == out["results"][1]["ingestion_id"]
    )


def test_resent_batch_reports_already_exists(saved):
    batch = [record("CUST-1"), record("CUST-2")]
    bulk.process_bulk_ingestion(None, batch, max_records=100)
    out = bulk.process_bulk_ingestion(None, batch, max_records=100)
    assert out["created"] == 0
    assert out["already_exists"] == 2


def test_probable_duplicate_in_batch_is_flagged(saved, monkeypatch):
    monkeypatch.setattr(bulk, "find_duplicates", lambda db, r: [PROBABLE])
    flagged = {}
    monkeypatch.setattr(
        bulk, "set_processing_status",
        lambda db, i, s: flagged.update(id=i, status=s),
    )
    out = bulk.process_bulk_ingestion(
        None, [record("CUST-1")], max_records=100
    )
    result = out["results"][0]
    assert result["processing_status"] == "duplicate_review"
    assert result["duplicates"][0]["ingestion_id"] == 9
    assert flagged["status"] == "duplicate_review"


def test_database_failure_fails_one_record_not_the_batch(
    saved, monkeypatch
):
    real_save = bulk.save_customer_ingestion

    def flaky_save(db, request, validation_result):
        if request.source_record_id == "CUST-2":
            raise SQLAlchemyError("connection dropped")
        return real_save(db, request, validation_result)

    monkeypatch.setattr(bulk, "save_customer_ingestion", flaky_save)
    out = bulk.process_bulk_ingestion(
        None,
        [record("CUST-1"), record("CUST-2"), record("CUST-3")],
        max_records=100,
    )
    assert [r["status"] for r in out["results"]] == [
        "created", "failed", "created",
    ]
    assert out["failed"] == 1
    assert out["results"][1]["errors"][0]["message"] == (
        "Database operation failed"
    )


def test_summary_counts_always_add_up(saved):
    out = bulk.process_bulk_ingestion(
        None,
        [record("CUST-1"), record("CUST-1"), {"nope": True}],
        max_records=100,
    )
    assert (
        out["created"] + out["already_exists"]
        + out["rejected"] + out["failed"]
    ) == out["total"] == len(out["results"])
