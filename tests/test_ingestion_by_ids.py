"""Tests for get_customer_ingestions_by_ids ordering/dedup rules."""

from types import SimpleNamespace

from app.repositories.ingestion import get_customer_ingestions_by_ids


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return iter(self._rows)


class FakeDb:
    """Returns rows in reverse ID order, like an unordered IN query."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def execute(self, statement):
        self.calls += 1
        return FakeResult(sorted(self.rows, key=lambda r: -r.id))


def rows(*ids):
    return [SimpleNamespace(id=i) for i in ids]


def test_results_follow_input_order_not_database_order():
    db = FakeDb(rows(1, 2, 3))
    result = get_customer_ingestions_by_ids(db, [2, 3, 1])
    assert [r.id for r in result] == [2, 3, 1]


def test_missing_ids_are_skipped():
    db = FakeDb(rows(1, 3))
    result = get_customer_ingestions_by_ids(db, [1, 99, 3])
    assert [r.id for r in result] == [1, 3]


def test_duplicate_ids_returned_once_at_first_position():
    db = FakeDb(rows(1, 2))
    result = get_customer_ingestions_by_ids(db, [2, 1, 2])
    assert [r.id for r in result] == [2, 1]


def test_empty_input_never_touches_database():
    db = FakeDb(rows(1))
    assert get_customer_ingestions_by_ids(db, []) == []
    assert db.calls == 0
