"""Golden-record list/search endpoint tests.

The repository query is faked at the API module boundary (the same
pattern as test_golden_api.py): these tests pin the HTTP contract
-- parameter defaults, forwarding, pagination shape and 422s --
while the SQL itself is covered in test_golden_repository.py.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db, get_write_db
from fastapi import FastAPI
from fastapi.testclient import TestClient

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


def make_record(record_id=10, **overrides):
    values = {
        "id": record_id,
        "golden_key": "email:ops@acme.example",
        "customer_name": "Acme Traders",
        "email": "ops@acme.example",
        "phone": "9876543210",
        "city": "Pune",
        "country": "India",
        "gst_number": None,
        "customer_type": "business",
        "source_ingestion_ids": [1, 2],
        "field_sources": {"customer_name": 1, "city": 2},
        "version": 2,
        "promoted_by": "sonu",
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture()
def calls(monkeypatch):
    """Fake the repository list query and capture how it was called."""
    captured = []

    def fake_list(db, **kwargs):
        captured.append(kwargs)
        return [make_record()], 1

    monkeypatch.setattr(ingestion_api, "list_golden_records", fake_list)
    return captured


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_list_defaults_to_recent_first_page(client, calls):
    response = client.get("/api/v1/ingestion/golden-records")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["limit"] == 20
    assert body["offset"] == 0
    assert body["items"][0]["customer_name"] == "Acme Traders"
    assert body["items"][0]["source_ingestion_ids"] == [1, 2]
    assert calls == [
        {
            "limit": 20,
            "offset": 0,
            "search": None,
            "customer_type": None,
            "city": None,
            "country": None,
            "sort": "recent",
        }
    ]


def test_list_forwards_search_filters_sort_and_paging(client, calls):
    response = client.get(
        "/api/v1/ingestion/golden-records",
        params={
            "search": "acme",
            "customer_type": "business",
            "city": "pune",
            "country": "india",
            "sort": "name",
            "limit": 5,
            "offset": 10,
        },
    )
    assert response.status_code == 200
    assert response.json()["limit"] == 5
    assert response.json()["offset"] == 10
    assert calls[0] == {
        "limit": 5,
        "offset": 10,
        "search": "acme",
        "customer_type": "business",
        "city": "pune",
        "country": "india",
        "sort": "name",
    }


def test_list_empty_result_is_an_empty_page(client, monkeypatch):
    monkeypatch.setattr(ingestion_api, "list_golden_records", lambda db, **kwargs: ([], 0))
    response = client.get("/api/v1/ingestion/golden-records", params={"search": "nobody"})
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "limit": 20, "offset": 0}


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"customer_type": "company"},
        {"sort": "newest"},
        {"search": "x" * 201},
        {"city": "x" * 101},
    ],
)
def test_list_invalid_parameters_are_422(client, calls, params):
    response = client.get("/api/v1/ingestion/golden-records", params=params)
    assert response.status_code == 422
    assert calls == []
