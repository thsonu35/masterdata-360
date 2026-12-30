"""Golden-record export endpoint tests.

The repository export query is faked at the API module boundary
(the same pattern as test_golden_list_api.py): these tests pin the
HTTP contract -- download headers, format selection, filter
forwarding, the configured cap and truncation reporting -- while
the serialisers and SQL are covered in their own test files.
"""

import csv
import io
import json
import re
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app.api.v1 import ingestion as ingestion_api
from app.database.dependencies import get_db, get_write_db
from fastapi import FastAPI
from fastapi.testclient import TestClient

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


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
        "field_sources": {"customer_name": 1},
        "version": 2,
        "promoted_by": "sonu",
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture()
def calls(monkeypatch):
    """Fake the repository export query and capture how it was called."""
    captured = []

    def fake_export(db, **kwargs):
        captured.append(kwargs)
        return [make_record()], 1

    monkeypatch.setattr(ingestion_api, "export_golden_records", fake_export)
    return captured


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(ingestion_api.router, prefix="/api/v1")
    app.dependency_overrides[get_write_db] = lambda: None
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_export_defaults_to_csv_download(client, calls):
    response = client.get("/api/v1/ingestion/golden-records/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert re.fullmatch(r'attachment; filename="golden-records-\d{8}-\d{6}\.csv"', disposition)
    assert response.headers["x-export-count"] == "1"
    assert response.headers["x-export-total"] == "1"
    assert response.headers["x-export-truncated"] == "false"
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows[0]["customer_name"] == "Acme Traders"
    assert rows[0]["source_ingestion_ids"] == "1;2"
    # The configured cap is what bounds the export query.
    assert calls == [
        {
            "max_records": ingestion_api.settings.GOLDEN_EXPORT_MAX_RECORDS,
            "search": None,
            "customer_type": None,
            "city": None,
            "country": None,
            "sort": "recent",
        }
    ]


def test_export_json_format_keeps_structured_fields(client, calls):
    response = client.get("/api/v1/ingestion/golden-records/export", params={"format": "json"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["content-disposition"].endswith('.json"')
    rows = json.loads(response.text)
    assert rows[0]["source_ingestion_ids"] == [1, 2]
    assert rows[0]["field_sources"] == {"customer_name": 1}


def test_export_forwards_search_filters_and_sort(client, calls):
    response = client.get(
        "/api/v1/ingestion/golden-records/export",
        params={
            "search": "acme",
            "customer_type": "business",
            "city": "pune",
            "country": "india",
            "sort": "name",
        },
    )
    assert response.status_code == 200
    assert calls[0]["search"] == "acme"
    assert calls[0]["customer_type"] == "business"
    assert calls[0]["city"] == "pune"
    assert calls[0]["country"] == "india"
    assert calls[0]["sort"] == "name"


def test_export_reports_truncation_when_total_exceeds_cap(client, monkeypatch):
    monkeypatch.setattr(
        ingestion_api,
        "export_golden_records",
        lambda db, **kwargs: ([make_record()], 5000),
    )
    response = client.get("/api/v1/ingestion/golden-records/export")
    assert response.headers["x-export-count"] == "1"
    assert response.headers["x-export-total"] == "5000"
    assert response.headers["x-export-truncated"] == "true"


def test_export_empty_result_is_a_header_only_csv(client, monkeypatch):
    monkeypatch.setattr(ingestion_api, "export_golden_records", lambda db, **kwargs: ([], 0))
    response = client.get("/api/v1/ingestion/golden-records/export")
    assert response.status_code == 200
    assert response.headers["x-export-count"] == "0"
    assert len(response.text.strip().splitlines()) == 1  # header only


@pytest.mark.parametrize(
    "params",
    [{"format": "xml"}, {"sort": "newest"}, {"customer_type": "partner"}],
)
def test_export_rejects_unknown_format_sort_and_type(client, calls, params):
    response = client.get("/api/v1/ingestion/golden-records/export", params=params)
    assert response.status_code == 422
    assert calls == []
