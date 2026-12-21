"""Candidate scoring/sorting in find_duplicates (DB faked out)."""

from types import SimpleNamespace

from sqlalchemy.dialects import postgresql

from app.repositories import ingestion as repo
from app.services import duplicates


def record(record_id, source="crm", **customer):
    return SimpleNamespace(
        id=record_id,
        source_system=source,
        source_record_id=f"{source.upper()}-{record_id}",
        raw_payload={"source_system": source, "customer": customer},
    )


def fake_candidates(monkeypatch, candidates):
    seen = {}

    def _find(db, match_keys, exclude_id=None, limit=50):
        seen["match_keys"] = match_keys
        seen["exclude_id"] = exclude_id
        return candidates

    monkeypatch.setattr(repo, "find_duplicate_candidates", _find)
    return seen


def test_find_duplicates_scores_and_sorts_best_first(monkeypatch):
    target = record(
        1,
        email="Priya@Example.com",
        phone="+91 98765 43210",
        gst_number="27AAAPL1234C1Z5",
    )
    same_business = record(2, source="erp", gst_number="27aaapl1234c1z5")
    same_contact = record(
        3, source="web", email="priya@example.com", phone="09876543210"
    )
    email_only = record(4, source="web", email="priya@example.com")
    unrelated = record(5, source="erp", email="other@example.com")
    seen = fake_candidates(
        monkeypatch, [email_only, unrelated, same_business, same_contact]
    )

    results = duplicates.find_duplicates(db=None, record=target)

    assert seen["exclude_id"] == 1
    assert seen["match_keys"] == {
        "email": "priya@example.com",
        "phone": "9876543210",
        "gst_number": "27AAAPL1234C1Z5",
    }
    assert [r["ingestion_id"] for r in results] == [3, 2, 4]
    assert results[0]["classification"] == "probable"
    assert results[0]["score"] == 60
    assert sorted(results[0]["matched_fields"]) == ["email", "phone"]
    assert results[1]["classification"] == "probable"  # GSTIN alone
    assert results[2]["classification"] == "possible"
    assert results[2]["source_system"] == "web"


def test_record_without_identity_keys_has_no_duplicates(monkeypatch):
    def _boom(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("candidate query should be skipped")

    monkeypatch.setattr(repo, "find_duplicate_candidates", _boom)
    target = record(1, customer_name="No Contact Details")
    assert duplicates.find_duplicates(db=None, record=target) == []


def test_candidate_query_compiles_for_postgres():
    """The JSONB candidate query must be valid PostgreSQL SQL."""
    captured = {}

    class FakeResult:
        def scalars(self):
            return []

    class FakeSession:
        def execute(self, statement):
            captured["sql"] = str(
                statement.compile(
                    dialect=postgresql.dialect(),
                    compile_kwargs={"literal_binds": True},
                )
            )
            return FakeResult()

    keys = {
        "email": "priya@example.com",
        "phone": "9876543210",
        "gst_number": "27AAAPL1234C1Z5",
    }
    assert repo.find_duplicate_candidates(FakeSession(), keys, exclude_id=1) == []
    sql = captured["sql"]
    assert "raw_payload" in sql
    assert "priya@example.com" in sql
    assert "9876543210" in sql
    assert "27AAAPL1234C1Z5" in sql
    assert "customer_ingestion.id != 1" in sql


def test_candidate_query_skips_missing_keys():
    class ExplodingSession:  # pragma: no cover - must not be called
        def execute(self, statement):
            raise AssertionError("no query expected without keys")

    keys = {"email": None, "phone": None, "gst_number": None}
    assert repo.find_duplicate_candidates(ExplodingSession(), keys) == []
