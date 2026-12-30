"""Serialise golden records for download (CSV and JSON).

The export is the steward's way out of the API: the same filtered
set the list endpoint shows, as a file a spreadsheet or another
system can consume. Both formats carry the same columns in the
same order (:data:`EXPORT_COLUMNS`); they differ only in how the
structured fields are represented:

- JSON keeps ``source_ingestion_ids`` as a list and
  ``field_sources`` as an object, so lineage survives intact.
- CSV flattens them -- lineage as a ``;``-joined list, field
  sources as a JSON string -- because a spreadsheet cell has no
  nested types. Timestamps are ISO 8601 in both.

CSV cells that a spreadsheet would read as a formula (leading
``=``, ``+``, ``-``, ``@``, tab or carriage return) are prefixed
with an apostrophe, the standard CSV-injection guard: a customer
name is untrusted input from a source system and must never become
an executable formula in a steward's spreadsheet.
"""

import csv
import io
import json
from collections.abc import Iterable
from datetime import datetime
from typing import Any

# Column order for both export formats: identity first, then the
# customer fields, then lineage/audit -- the order a steward reads.
EXPORT_COLUMNS = (
    "id",
    "golden_key",
    "customer_name",
    "email",
    "phone",
    "city",
    "country",
    "gst_number",
    "customer_type",
    "source_ingestion_ids",
    "field_sources",
    "version",
    "promoted_by",
    "created_at",
    "updated_at",
)

_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def export_row(record: Any) -> dict[str, Any]:
    """Flatten one golden record into an ordered export row.

    Works on the ORM model and on any object with the same
    attributes. ``None`` stays ``None`` here; each serialiser
    decides how to render it (JSON ``null``, empty CSV cell).
    """
    return {
        "id": record.id,
        "golden_key": record.golden_key,
        "customer_name": record.customer_name,
        "email": record.email,
        "phone": record.phone,
        "city": record.city,
        "country": record.country,
        "gst_number": record.gst_number,
        "customer_type": record.customer_type,
        "source_ingestion_ids": list(record.source_ingestion_ids or []),
        "field_sources": dict(record.field_sources or {}),
        "version": record.version,
        "promoted_by": record.promoted_by,
        "created_at": _iso(record.created_at),
        "updated_at": _iso(record.updated_at),
    }


def records_to_json(records: Iterable[Any]) -> str:
    """Render records as a JSON array of export rows.

    ``ensure_ascii=False`` keeps names in their own script instead
    of ``\\uXXXX`` escapes; the endpoint serves UTF-8 either way.
    """
    rows = [export_row(record) for record in records]
    return json.dumps(rows, ensure_ascii=False, indent=2) + "\n"


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        text = ";".join(str(item) for item in value)
    elif isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text = str(value)
    if text.startswith(_FORMULA_LEADERS):
        # Neutralise spreadsheet formula injection; the apostrophe
        # is display-only in Excel/Sheets and keeps the value text.
        text = "'" + text
    return text


def records_to_csv(records: Iterable[Any]) -> str:
    """Render records as CSV with a header row, CRLF line endings.

    The stdlib ``csv`` writer handles quoting (commas, quotes and
    newlines inside names/cities); ``lineterminator`` is pinned to
    CRLF because that is what spreadsheet tools expect.
    """
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPORT_COLUMNS)
    for record in records:
        row = export_row(record)
        writer.writerow([_csv_cell(row[column]) for column in EXPORT_COLUMNS])
    return buffer.getvalue()
