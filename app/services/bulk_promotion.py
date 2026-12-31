"""Bulk promotion of approved records to golden records.

A batch is *not* all-or-nothing, mirroring bulk ingestion: each
ingestion ID is promoted independently, in submission order, and
gets its own result. A missing ID, a record that is not
``approved`` yet, or a database failure on one record therefore
never discards the promotions around it, and the steward can fix
just the records named in the results and re-send them.

An ID repeated within the same batch is promoted only once:
later occurrences come back as ``duplicate`` instead of
re-promoting, so a copy-paste error in the request cannot bump
a golden record's ``version`` twice for one steward action.
Re-sending a whole batch afterwards is still safe -- promotion
itself is idempotent (see ``app.services.promotion``).
"""

import logging

from app.repositories.ingestion import get_customer_ingestion
from app.services.golden import PromotionNotAllowedError
from app.services.promotion import promote_ingestion
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger("app.ingestion.bulk_promotion")


class BulkPromotionTooLargeError(ValueError):
    """The batch exceeds the configured per-request record cap."""

    def __init__(self, received: int, maximum: int):
        super().__init__(
            f"bulk promotion accepts at most {maximum} records per request, got {received}"
        )
        self.received = received
        self.maximum = maximum


def _promote_one(
    db: Session,
    index: int,
    ingestion_id: int,
    promoted_by: str,
) -> dict:
    try:
        ingestion = get_customer_ingestion(db, ingestion_id)
        if ingestion is None:
            return {
                "index": index,
                "ingestion_id": ingestion_id,
                "status": "not_found",
                "error": "Customer ingestion not found",
            }
        result = promote_ingestion(db, ingestion, promoted_by=promoted_by)
    except PromotionNotAllowedError as exc:
        return {
            "index": index,
            "ingestion_id": ingestion_id,
            "status": "not_approved",
            "processing_status": ingestion.processing_status,
            "error": str(exc),
        }
    except SQLAlchemyError:
        # Roll back so a failed record (including a failed lookup,
        # which leaves the transaction aborted) cannot poison the
        # records after it; they start from a clean session.
        db.rollback()
        logger.exception(
            "database operation failed promoting bulk record %d",
            index,
            extra={"ingestion_id": ingestion_id},
        )
        return {
            "index": index,
            "ingestion_id": ingestion_id,
            "status": "failed",
            "error": "Database operation failed",
        }

    record = result["golden_record"]
    return {
        "index": index,
        "ingestion_id": ingestion_id,
        "status": "promoted",
        "processing_status": ingestion.processing_status,
        "golden_record_id": record.id,
        "golden_key": result["golden_key"],
        "created": result["created"],
        "changed_fields": result["changed_fields"],
        "version": record.version,
    }


def process_bulk_promotion(
    db: Session,
    ingestion_ids: list[int],
    *,
    promoted_by: str,
    max_records: int,
) -> dict:
    """Promote every ID, returning per-record results and counts.

    Raises :class:`BulkPromotionTooLargeError` before touching
    the database when the batch exceeds ``max_records`` -- an
    oversized batch is rejected whole rather than silently
    truncated, exactly like bulk ingestion.
    """
    if len(ingestion_ids) > max_records:
        raise BulkPromotionTooLargeError(len(ingestion_ids), max_records)

    results = []
    seen: set[int] = set()
    for index, ingestion_id in enumerate(ingestion_ids):
        if ingestion_id in seen:
            results.append(
                {
                    "index": index,
                    "ingestion_id": ingestion_id,
                    "status": "duplicate",
                    "error": (
                        f"ingestion {ingestion_id} appears more than once "
                        "in this batch; only the first occurrence is promoted"
                    ),
                }
            )
            continue
        seen.add(ingestion_id)
        results.append(_promote_one(db, index, ingestion_id, promoted_by))

    summary = {
        "total": len(results),
        "promoted": 0,
        "not_found": 0,
        "not_approved": 0,
        "duplicate": 0,
        "failed": 0,
        "results": results,
    }
    for result in results:
        summary[result["status"]] += 1
    logger.info(
        "bulk promotion by %s: %d total, %d promoted, %d not_found, "
        "%d not_approved, %d duplicate, %d failed",
        promoted_by,
        summary["total"],
        summary["promoted"],
        summary["not_found"],
        summary["not_approved"],
        summary["duplicate"],
        summary["failed"],
    )
    return summary
