"""Golden-record export serialiser tests.

Pins the file contract a steward's spreadsheet / downstream system
sees: column order, CSV flattening of lineage and field sources,
formula-injection guarding, and JSON keeping the structured
fields intact.
"""

import csv
import io
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app.services.golden_export import (
    EXPORT_COLUMNS,
    export_row,
    records_to_csv,
    records_to_json,
)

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
        "gst_number": "27ABCDE1234F1Z5",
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


def test_export_row_keeps_column_order_and_iso_timestamps():
    row = export_row(make_record())
    assert list(row) == list(EXPORT_COLUMNS)
    assert row["created_at"] == "2026-12-30T12:00:00+00:00"
    assert row["source_ingestion_ids"] == [1, 2]
    assert row["field_sources"] == {"customer_name": 1, "city": 2}


def test_export_row_defaults_empty_lineage_and_sources():
    row = export_row(make_record(source_ingestion_ids=None, field_sources=None, email=None))
    assert row["source_ingestion_ids"] == []
    assert row["field_sources"] == {}
    assert row["email"] is None


def test_json_export_keeps_structured_fields_and_unicode():
    payload = records_to_json([make_record(customer_name="मुंबई ट्रेडर्स")])
    rows = json.loads(payload)
    assert rows[0]["customer_name"] == "मुंबई ट्रेडर्स"
    assert "मुंबई" in payload  # not \uXXXX-escaped
    assert rows[0]["source_ingestion_ids"] == [1, 2]
    assert rows[0]["field_sources"] == {"city": 2, "customer_name": 1}
    assert payload.endswith("\n")


def test_json_export_of_no_records_is_an_empty_array():
    assert json.loads(records_to_json([])) == []


def test_csv_export_header_flattening_and_crlf():
    payload = records_to_csv([make_record()])
    assert payload.startswith(",".join(EXPORT_COLUMNS) + "\r\n")
    rows = list(csv.DictReader(io.StringIO(payload)))
    assert rows[0]["customer_name"] == "Acme Traders"
    assert rows[0]["source_ingestion_ids"] == "1;2"
    assert json.loads(rows[0]["field_sources"]) == {"city": 2, "customer_name": 1}
    assert rows[0]["version"] == "2"


def test_csv_export_of_no_records_is_header_only():
    payload = records_to_csv([])
    assert payload == ",".join(EXPORT_COLUMNS) + "\r\n"


def test_csv_export_quotes_commas_quotes_and_newlines():
    record = make_record(customer_name='Acme, "Best" Traders\nPune')
    rows = list(csv.DictReader(io.StringIO(records_to_csv([record]))))
    assert rows[0]["customer_name"] == 'Acme, "Best" Traders\nPune'


def test_csv_export_renders_none_as_empty_cell():
    record = make_record(email=None, gst_number=None, promoted_by=None)
    rows = list(csv.DictReader(io.StringIO(records_to_csv([record]))))
    assert rows[0]["email"] == ""
    assert rows[0]["gst_number"] == ""
    assert rows[0]["promoted_by"] == ""


@pytest.mark.parametrize("name", ["=2+5", "+SUM(A1:A9)", "-2+3", "@SUM(1+1)", "\t=2+5"])
def test_csv_export_neutralises_formula_leading_cells(name):
    rows = list(csv.DictReader(io.StringIO(records_to_csv([make_record(customer_name=name)]))))
    assert rows[0]["customer_name"] == "'" + name


def test_json_export_does_not_apply_the_csv_formula_guard():
    rows = json.loads(records_to_json([make_record(customer_name="=2+5")]))
    assert rows[0]["customer_name"] == "=2+5"
