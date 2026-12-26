"""Bulk customer ingestion with per-record results.

A batch is *not* all-or-nothing: each record is validated, stored
and duplicate-checked independently, in submission order, and gets
its own result. One malformed record, one record belonging to a
different source system than the caller's API key, or one database
failure therefore never discards the records around it. Records
already known under ``(source_system, source_record_id)`` -- from an
earlier batch or earlier in the same batch -- come back as
``already_exists``, exactly like the single-record endpoint, so
re-sending a batch is safe.
"""

import logging

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.repositories.ingestion import (
    get_customer_ingestion,
    save_customer_ingestion,
    set_processing_status,
)
from app.schemas.ingestion import CustomerIngestionRequest
from app.services.duplicates import find_duplicates
from app.services.ingestion import validate_customer_data

logger = logging.getLogger("app.ingestion.bulk")


class BulkTooLargeError(ValueError):
    """The batch exceeds the configured per-request record cap."""

    def __init__(self, received: int, maximum: int):
        super().__init__(
            f"bulk ingestion accepts at most {maximum} records "
            f"per request, got {received}"
        )
        self.received = received
        self.maximum = maximum


def _rejected(index: int, errors: list[dict], raw) -> dict:
    result = {
        "index": index,
        "status": "rejected",
        "errors": errors,
    }
    if isinstance(raw, dict):
        # Echo the caller's identifiers when they are usable, so a
        # rejected record can be matched back to its source row.
        for field in ("source_system", "source_record_id"):
            value = raw.get(field)
            if isinstance(value, str) and value:
                result[field] = value
    return result


def _ingest_one(
    db: Session,
    index: int,
    raw,
    authenticated_source: str | None,
) -> dict:
    try:
        request = CustomerIngestionRequest.model_validate(raw)
    except ValidationError as exc:
        return _rejected(
            index,
            [
                {
                    "field": ".".join(str(p) for p in error["loc"]),
                    "message": error["msg"],
                }
                for error in exc.errors()
            ],
            raw,
        )

    # Same source binding as the single-record endpoint, applied
    # per record: a key may only write for its own source system.
    if authenticated_source is not None and (
        request.source_system != authenticated_source
    ):
        return _rejected(
            index,
            [
                {
                    "field": "source_system",
                    "message": (
                        "API key is not authorised to write records "
                        f"for source system '{request.source_system}'"
                    ),
                }
            ],
            raw,
        )

    validation_result = validate_customer_data(request)
    try:
        saved = save_customer_ingestion(
            db=db,
            request=request,
            validation_result=validation_result,
        )
        duplicates = []
        processing_status = "validated"
        if saved["created"]:
            stored = get_customer_ingestion(db, saved["ingestion_id"])
            if stored is not None:
                duplicates = find_duplicates(db, stored)
            if any(
                d["classification"] == "probable" for d in duplicates
            ):
                processing_status = "duplicate_review"
                set_processing_status(
                    db, saved["ingestion_id"], processing_status
                )
    except SQLAlchemyError:
        # save_customer_ingestion / set_processing_status roll back
        # their own transaction; later records start clean.
        logger.exception(
            "database operation failed for bulk record %d", index,
            extra={"source_system": request.source_system},
        )
        return {
            "index": index,
            "status": "failed",
            "source_system": request.source_system,
            "source_record_id": request.source_record_id,
            "errors": [
                {
                    "field": "",
                    "message": "Database operation failed",
                }
            ],
        }

    return {
        "index": index,
        "status": "created" if saved["created"] else "already_exists",
        "source_system": request.source_system,
        "source_record_id": request.source_record_id,
        "ingestion_id": saved["ingestion_id"],
        "quality_status": validation_result["quality_status"],
        "processing_status": processing_status,
        "warnings": validation_result["warnings"],
        "duplicates": duplicates,
    }


def process_bulk_ingestion(
    db: Session,
    records: list,
    *,
    authenticated_source: str | None = None,
    max_records: int,
) -> dict:
    """Ingest every record, returning results and summary counts.

    Raises :class:`BulkTooLargeError` before touching the database
    when the batch exceeds ``max_records`` -- an oversized batch is
    rejected whole rather than silently truncated.
    """
    if len(records) > max_records:
        raise BulkTooLargeError(len(records), max_records)

    results = [
        _ingest_one(db, index, raw, authenticated_source)
        for index, raw in enumerate(records)
    ]
    summary = {
        "total": len(results),
        "created": 0,
        "already_exists": 0,
        "rejected": 0,
        "failed": 0,
        "results": results,
    }
    for result in results:
        summary[result["status"]] += 1
    logger.info(
        "bulk ingestion: %d total, %d created, %d already_exists, "
        "%d rejected, %d failed",
        summary["total"],
        summary["created"],
        summary["already_exists"],
        summary["rejected"],
        summary["failed"],
    )
    return summary
