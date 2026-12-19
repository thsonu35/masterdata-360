"""Filters on GET /api/v1/ingestion/customers.

Covers the API layer (filters are validated and passed through) and the
repository layer (the same conditions apply to the count and the page).
No database is needed: the repository test captures the generated SQL.
"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db
from app.repositories.ingestion import list_customer_ingestions

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc)


def make_record(record_id=1):
    return SimpleNamespace(
        id=record_id,
        source_system="crm",
        source_record_id=f"CUST-{record_id}",
        raw_payload={"source_system": "crm"},
        quality_status="warning",
        processing_status="validated",
        validation_warnings=[],
        received_at=NOW,
        processed_at=None,
        created_at=NOW,
        updated_at=NOW,
    )


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_list_ingestions_passes_filters_through(client, monkeypatch):
    seen = {}

    def fake_list(db, limit, offset, **filters):
        seen.update(limit=limit, offset=offset, **filters)
        return [make_record(9)], 1

    monkeypatch.setattr(ingestion_api, "list_customer_ingestions", fake_list)
    response = client.get(
        "/api/v1/ingestion/customers",
        params={
            "source_system": "crm",
            "quality_status": "warning",
            "processing_status": "validated",
        },
    )

    assert response.status_code == 200
    assert seen == {
        "limit": 20,
        "offset": 0,
        "source_system": "crm",
        "quality_status": "warning",
        "processing_status": "validated",
    }
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["quality_status"] == "warning"


@pytest.mark.parametrize(
    "params",
    [
        {"quality_status": "excellent"},
        {"processing_status": "done"},
        {"source_system": "x"},
    ],
)
def test_list_ingestions_rejects_invalid_filters(client, params):
    response = client.get("/api/v1/ingestion/customers", params=params)
    assert response.status_code == 422


class FakeResult:
    def __init__(self, scalar=None, rows=()):
        self._scalar = scalar
        self._rows = list(rows)

    def scalar_one(self):
        return self._scalar

    def scalars(self):
        return iter(self._rows)


class FakeSession:
    """Records every statement instead of talking to PostgreSQL."""

    def __init__(self, total=3, rows=()):
        self.statements = []
        self._results = [FakeResult(scalar=total), FakeResult(rows=rows)]

    def execute(self, statement):
        self.statements.append(statement)
        return self._results.pop(0)


def compiled(statement):
    return str(
        statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_repository_applies_filters_to_count_and_page():
    record = make_record(9)
    db = FakeSession(total=1, rows=[record])

    items, total = list_customer_ingestions(
        db,
        limit=10,
        offset=0,
        source_system="crm",
        quality_status="warning",
        processing_status="validated",
    )

    assert total == 1
    assert items == [record]
    count_sql, page_sql = (compiled(s) for s in db.statements)
    for sql in (count_sql, page_sql):
        assert "source_system = 'crm'" in sql
        assert "quality_status = 'warning'" in sql
        assert "processing_status = 'validated'" in sql
    assert "count(" in count_sql
    assert "LIMIT 10" in page_sql


def test_repository_without_filters_has_no_where_clause():
    db = FakeSession(total=0, rows=[])

    items, total = list_customer_ingestions(db)

    assert (items, total) == ([], 0)
    for statement in db.statements:
        assert "WHERE" not in compiled(statement)
