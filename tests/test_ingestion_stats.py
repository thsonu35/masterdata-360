"""GET /api/v1/ingestion/stats — API shape and repository aggregation."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db
from app.repositories.ingestion import get_ingestion_stats

STATS = {
    "total": 5,
    "by_quality_status": {"passed": 3, "warning": 2},
    "by_processing_status": {"validated": 5},
    "by_source_system": {"crm": 4, "erp": 1},
}


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_stats_endpoint_returns_aggregates(client, monkeypatch):
    monkeypatch.setattr(ingestion_api, "get_ingestion_stats", lambda db: STATS)
    response = client.get("/api/v1/ingestion/stats")
    assert response.status_code == 200
    assert response.json() == STATS


class FakeResult:
    def __init__(self, scalar=None, rows=()):
        self._scalar = scalar
        self._rows = list(rows)

    def scalar_one(self):
        return self._scalar

    def all(self):
        return self._rows


class FakeSession:
    def __init__(self, results):
        self.statements = []
        self._results = list(results)

    def execute(self, statement):
        self.statements.append(statement)
        return self._results.pop(0)


def test_repository_stats_groups_by_each_dimension():
    db = FakeSession(
        [
            FakeResult(scalar=5),
            FakeResult(rows=[("passed", 3), ("warning", 2)]),
            FakeResult(rows=[("validated", 5)]),
            FakeResult(rows=[("crm", 4), ("erp", 1)]),
        ]
    )

    assert get_ingestion_stats(db) == STATS

    sql = [
        str(s.compile(dialect=postgresql.dialect()))
        for s in db.statements
    ]
    assert "count(" in sql[0]
    assert "GROUP BY" in sql[1] and "quality_status" in sql[1]
    assert "GROUP BY" in sql[2] and "processing_status" in sql[2]
    assert "GROUP BY" in sql[3] and "source_system" in sql[3]


def test_repository_stats_empty_table():
    db = FakeSession(
        [FakeResult(scalar=0), FakeResult(), FakeResult(), FakeResult()]
    )
    stats = get_ingestion_stats(db)
    assert stats == {
        "total": 0,
        "by_quality_status": {},
        "by_processing_status": {},
        "by_source_system": {},
    }
