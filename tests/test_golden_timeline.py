"""Timeline builder tests: lineage order, supplied fields, events."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services.timeline import build_timeline

T0 = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


def make_ingestion(record_id, *, received_hours=0, reviewed_hours=None):
    return SimpleNamespace(
        id=record_id,
        source_system="crm" if record_id % 2 else "erp",
        source_record_id=f"C-{record_id}",
        processing_status="approved",
        quality_status="passed",
        reviewed_by="sonu" if reviewed_hours is not None else None,
        review_note=None,
        received_at=T0 + timedelta(hours=received_hours),
        reviewed_at=(
            T0 + timedelta(hours=reviewed_hours)
            if reviewed_hours is not None
            else None
        ),
    )


def make_golden(**overrides):
    values = {
        "id": 10,
        "golden_key": "email:ops@acme.example",
        "source_ingestion_ids": [1, 2],
        "field_sources": {"customer_name": 1, "city": 2, "email": 1},
        "version": 2,
        "promoted_by": "sonu",
        "created_at": T0 + timedelta(hours=5),
        "updated_at": T0 + timedelta(hours=9),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_sources_follow_lineage_order_not_fetch_order():
    timeline = build_timeline(
        make_golden(),
        [make_ingestion(2, received_hours=3), make_ingestion(1)],
    )
    assert [s["ingestion_id"] for s in timeline["sources"]] == [1, 2]
    assert [s["position"] for s in timeline["sources"]] == [1, 2]
    assert timeline["source_count"] == 2
    assert timeline["missing_source_count"] == 0


def test_supplied_fields_are_reverse_of_field_sources_sorted():
    timeline = build_timeline(make_golden(), [make_ingestion(1), make_ingestion(2)])
    assert timeline["sources"][0]["supplied_fields"] == ["customer_name", "email"]
    assert timeline["sources"][1]["supplied_fields"] == ["city"]


def test_missing_lineage_record_is_reported_not_dropped():
    timeline = build_timeline(make_golden(), [make_ingestion(1)])
    missing = timeline["sources"][1]
    assert missing["found"] is False
    assert missing["ingestion_id"] == 2
    assert missing["supplied_fields"] == ["city"]
    assert timeline["missing_source_count"] == 1


def test_events_are_chronological_with_golden_milestones():
    timeline = build_timeline(
        make_golden(),
        [
            make_ingestion(1, received_hours=0, reviewed_hours=4),
            make_ingestion(2, received_hours=3, reviewed_hours=8),
        ],
    )
    types = [e["event_type"] for e in timeline["events"]]
    assert types == [
        "ingestion_received",
        "ingestion_received",
        "ingestion_reviewed",
        "golden_created",
        "ingestion_reviewed",
        "golden_updated",
    ]
    stamps = [e["occurred_at"] for e in timeline["events"]]
    assert stamps == sorted(stamps)


def test_no_updated_event_when_never_updated():
    golden = make_golden(
        source_ingestion_ids=[1],
        version=1,
        updated_at=T0 + timedelta(hours=5),
    )
    timeline = build_timeline(golden, [make_ingestion(1)])
    assert "golden_updated" not in [e["event_type"] for e in timeline["events"]]


def test_empty_lineage_still_reports_golden_creation():
    golden = make_golden(source_ingestion_ids=[], field_sources={}, version=1)
    timeline = build_timeline(golden, [])
    assert timeline["sources"] == []
    assert timeline["source_count"] == 0
    assert timeline["events"][0]["event_type"] == "golden_created"
    assert timeline["events"][0]["ingestion_id"] is None
