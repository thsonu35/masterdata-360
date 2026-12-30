"""Golden-record repository query tests, without a real database.

A fake session captures each statement and returns canned results,
so these tests pin the SQL the repository builds -- search
escaping, case-insensitive exact filters, stable sort orders and
the stats aggregation -- without needing PostgreSQL. End-to-end
behaviour against a real database is exercised by running the API
against the docker-compose stack (see docs/golden-record.md).
"""

from types import SimpleNamespace

import pytest
from app.repositories import golden as golden_repo
from sqlalchemy.dialects import postgresql


class FakeResult:
    def __init__(self, *, scalar=None, items=None, rows=None, one=None):
        self._scalar = scalar
        self._items = items or []
        self._rows = rows or []
        self._one = one

    def scalar_one(self):
        return self._scalar

    def scalars(self):
        return iter(self._items)

    def all(self):
        return self._rows

    def one(self):
        return self._one


class FakeSession:
    """Returns queued results in order and records every statement."""

    def __init__(self, results):
        self._results = list(results)
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return self._results.pop(0)


def compiled(statement):
    """(sql, params) for a statement, compiled for PostgreSQL."""
    rendered = statement.compile(dialect=postgresql.dialect())
    return str(rendered), rendered.params


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("acme", "acme"),
        ("100%", r"100\%"),
        ("a_b", r"a\_b"),
        (r"back\slash", r"back\\slash"),
        ("50%_off\\", r"50\%\_off\\"),
    ],
)
def test_escape_like_neutralises_wildcards(term, expected):
    assert golden_repo.escape_like(term) == expected


def test_list_search_escapes_pattern_and_matches_identity_fields():
    record = SimpleNamespace(id=10)
    db = FakeSession([FakeResult(scalar=1), FakeResult(items=[record])])
    items, total = golden_repo.list_golden_records(db, search=" 100%_acme ")
    assert (items, total) == ([record], 1)

    count_sql, count_params = compiled(db.statements[0])
    list_sql, _ = compiled(db.statements[1])
    # The same filtered conditions drive count and page.
    assert "ILIKE" in count_sql and "ILIKE" in list_sql
    assert r"%100\%\_acme%" in count_params.values()
    for column in ("customer_name", "email", "phone", "gst_number", "golden_key"):
        assert column in list_sql
    # Default sort: most recently updated first, id as tie-breaker.
    assert "ORDER BY" in list_sql and "updated_at DESC" in list_sql


def test_list_exact_filters_are_case_insensitive_for_place():
    db = FakeSession([FakeResult(scalar=0), FakeResult(items=[])])
    golden_repo.list_golden_records(
        db, customer_type="business", city=" pune ", country="INDIA", sort="name"
    )
    sql, params = compiled(db.statements[1])
    assert "lower(mdm_golden.customer_golden_record.city)" in sql
    assert "lower(mdm_golden.customer_golden_record.country)" in sql
    assert "pune" in params.values() and "india" in params.values()
    assert "business" in params.values()
    assert "lower(mdm_golden.customer_golden_record.customer_name)" in sql


def test_list_blank_search_and_place_filters_are_ignored():
    db = FakeSession([FakeResult(scalar=0), FakeResult(items=[])])
    golden_repo.list_golden_records(db, search="   ", city="", country="  ")
    sql, _ = compiled(db.statements[1])
    assert "ILIKE" not in sql and "WHERE" not in sql


def test_list_unknown_sort_is_rejected_before_querying():
    db = FakeSession([])
    with pytest.raises(ValueError, match="unknown golden-record sort"):
        golden_repo.list_golden_records(db, sort="newest")
    assert db.statements == []


def test_stats_aggregates_coverage_lineage_and_breakdowns():
    aggregate = SimpleNamespace(
        total=3,
        with_email=3,
        with_phone=2,
        with_gst_number=1,
        multi_source=1,
        total_promotions=5,
    )
    db = FakeSession(
        [
            FakeResult(one=aggregate),
            FakeResult(rows=[("business", 2), ("individual", 1)]),
            FakeResult(rows=[("Pune", 2), ("Mumbai", 1)]),
            FakeResult(rows=[("India", 3)]),
        ]
    )
    stats = golden_repo.get_golden_stats(db)
    assert stats == {
        "total": 3,
        "by_customer_type": {"business": 2, "individual": 1},
        "by_city": {"Pune": 2, "Mumbai": 1},
        "by_country": {"India": 3},
        "with_email": 3,
        "with_phone": 2,
        "with_gst_number": 1,
        "multi_source": 1,
        "total_promotions": 5,
    }
    aggregate_sql, _ = compiled(db.statements[0])
    assert "jsonb_array_length" in aggregate_sql
    assert "coalesce(sum" in aggregate_sql
    # Breakdowns skip null/empty values instead of a null key.
    city_sql, _ = compiled(db.statements[2])
    assert "IS NOT NULL" in city_sql and "GROUP BY" in city_sql


def test_export_query_caps_rows_and_counts_whole_filtered_set():
    record = SimpleNamespace(id=10)
    db = FakeSession([FakeResult(scalar=5000), FakeResult(items=[record])])
    items, total = golden_repo.export_golden_records(db, max_records=1000, city="pune", sort="name")
    assert (items, total) == ([record], 5000)

    count_sql, _ = compiled(db.statements[0])
    export_sql, export_params = compiled(db.statements[1])
    # Same filter on count and rows; the cap is a LIMIT, no OFFSET.
    assert "lower(mdm_golden.customer_golden_record.city)" in count_sql
    assert "lower(mdm_golden.customer_golden_record.city)" in export_sql
    assert "LIMIT" in export_sql and "OFFSET" not in export_sql
    assert 1000 in export_params.values()
    assert "lower(mdm_golden.customer_golden_record.customer_name)" in export_sql


def test_export_unknown_sort_and_bad_cap_rejected_before_querying():
    db = FakeSession([])
    with pytest.raises(ValueError, match="unknown golden-record sort"):
        golden_repo.export_golden_records(db, max_records=10, sort="newest")
    with pytest.raises(ValueError, match="max_records"):
        golden_repo.export_golden_records(db, max_records=0)
    assert db.statements == []
