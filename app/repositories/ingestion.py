from datetime import UTC, datetime

from app.models.ingestion import CustomerIngestion
from app.schemas.ingestion import CustomerIngestionRequest
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session


def save_customer_ingestion(
    db: Session,
    request: CustomerIngestionRequest,
    validation_result: dict,
) -> dict:

    try:
        statement = (
            insert(CustomerIngestion)
            .values(
                source_system=request.source_system,
                source_record_id=request.source_record_id,
                raw_payload=request.model_dump(mode="json"),
                quality_status=validation_result["quality_status"],
                processing_status="validated",
                validation_warnings=validation_result["warnings"],
            )
            .on_conflict_do_nothing(constraint="uq_customer_source_record")
            .returning(CustomerIngestion.id)
        )

        ingestion_id = db.execute(statement).scalar_one_or_none()

        if ingestion_id is None:
            existing_id = db.execute(
                select(CustomerIngestion.id).where(
                    CustomerIngestion.source_system == request.source_system,
                    CustomerIngestion.source_record_id == request.source_record_id,
                )
            ).scalar_one()

            db.commit()

            return {
                "created": False,
                "ingestion_id": existing_id,
                "message": "Source record already exists",
            }

        db.commit()

        return {
            "created": True,
            "ingestion_id": ingestion_id,
            "message": "Customer ingestion saved successfully",
        }

    except Exception:
        db.rollback()
        raise


def get_customer_ingestion(db: Session, ingestion_id: int) -> CustomerIngestion | None:
    return db.execute(
        select(CustomerIngestion).where(CustomerIngestion.id == ingestion_id)
    ).scalar_one_or_none()


def list_customer_ingestions(
    db: Session,
    limit: int = 20,
    offset: int = 0,
    source_system: str | None = None,
    quality_status: str | None = None,
    processing_status: str | None = None,
) -> tuple[list[CustomerIngestion], int]:
    """List ingestions, newest first, with optional exact-match filters.

    The same filters apply to the total count, so ``total`` always
    describes the filtered result set, not the whole table.
    """
    conditions = []
    if source_system is not None:
        conditions.append(CustomerIngestion.source_system == source_system)
    if quality_status is not None:
        conditions.append(CustomerIngestion.quality_status == quality_status)
    if processing_status is not None:
        conditions.append(CustomerIngestion.processing_status == processing_status)

    total = db.execute(
        select(func.count()).select_from(CustomerIngestion).where(*conditions)
    ).scalar_one()
    items = list(
        db.execute(
            select(CustomerIngestion)
            .where(*conditions)
            .order_by(CustomerIngestion.id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars()
    )
    return items, total


def get_ingestion_stats(db: Session) -> dict:
    """Aggregate ingestion counts by quality, processing and source."""

    def counts_by(column) -> dict[str, int]:
        rows = db.execute(
            select(column, func.count())
            .select_from(CustomerIngestion)
            .group_by(column)
            .order_by(func.count().desc(), column)
        ).all()
        return {value: count for value, count in rows}

    total = db.execute(select(func.count()).select_from(CustomerIngestion)).scalar_one()
    return {
        "total": total,
        "by_quality_status": counts_by(CustomerIngestion.quality_status),
        "by_processing_status": counts_by(CustomerIngestion.processing_status),
        "by_source_system": counts_by(CustomerIngestion.source_system),
    }


def find_duplicate_candidates(
    db: Session,
    match_keys: dict[str, str | None],
    exclude_id: int | None = None,
    limit: int = 50,
) -> list[CustomerIngestion]:
    """Fetch records sharing at least one normalised identity key.

    Identity fields live inside the JSONB raw payload, so the query
    extracts ``raw_payload -> 'customer' ->> field`` and compares in
    normalised form: email lower-cased, GSTIN upper-cased, and phone
    reduced to digits with an Indian country/trunk prefix stripped --
    mirroring ``app.services.duplicates.normalize_*``. This is a
    coarse candidate filter; exact scoring happens in Python so the
    rules live in one place.
    """
    customer = CustomerIngestion.raw_payload["customer"]

    conditions = []
    if match_keys.get("email"):
        conditions.append(func.lower(func.trim(customer["email"].astext)) == match_keys["email"])
    if match_keys.get("gst_number"):
        conditions.append(
            func.upper(func.trim(customer["gst_number"].astext)) == match_keys["gst_number"]
        )
    if match_keys.get("phone"):
        digits = func.regexp_replace(customer["phone"].astext, r"\D", "", "g")
        # Strip a leading 91 (12 digits) or 0 (11 digits) so stored
        # numbers compare equal to the normalised 10-digit mobile.
        normalised = func.regexp_replace(digits, r"^(91|0)([6-9][0-9]{9})$", r"\2")
        conditions.append(normalised == match_keys["phone"])

    if not conditions:
        return []

    statement = (
        select(CustomerIngestion)
        .where(or_(*conditions))
        .order_by(CustomerIngestion.id.desc())
        .limit(limit)
    )
    if exclude_id is not None:
        statement = statement.where(CustomerIngestion.id != exclude_id)
    return list(db.execute(statement).scalars())


def set_processing_status(db: Session, ingestion_id: int, processing_status: str) -> None:
    """Move one ingestion to a new processing status and commit."""
    try:
        db.execute(
            update(CustomerIngestion)
            .where(CustomerIngestion.id == ingestion_id)
            .values(processing_status=processing_status)
        )
        db.commit()
    except Exception:
        db.rollback()
        raise


def apply_approval_transition(
    db: Session,
    ingestion_id: int,
    *,
    allowed_from,
    target_status: str,
    reviewed_by: str,
    review_note: str | None,
) -> CustomerIngestion | None:
    """Move a record to ``target_status`` if it is still reviewable.

    The current-status check lives in the UPDATE's WHERE clause, so
    two stewards acting at once cannot both win: the loser's update
    matches no row and this returns None instead of overwriting the
    winner's decision. The review audit fields are written in the
    same statement, and ``processed_at`` is stamped on a final
    approve/reject decision (cleared again on resubmit).
    """
    now = datetime.now(UTC)
    values = {
        "processing_status": target_status,
        "reviewed_by": reviewed_by,
        "review_note": review_note,
        "reviewed_at": now,
        "processed_at": (now if target_status in ("approved", "rejected") else None),
    }
    try:
        updated_id = db.execute(
            update(CustomerIngestion)
            .where(
                CustomerIngestion.id == ingestion_id,
                CustomerIngestion.processing_status.in_(sorted(allowed_from)),
            )
            .values(**values)
            .returning(CustomerIngestion.id)
        ).scalar_one_or_none()
        if updated_id is None:
            db.rollback()
            return None
        db.commit()
    except Exception:
        db.rollback()
        raise
    # expire_on_commit may leave the identity map stale; re-read.
    db.expire_all()
    return get_customer_ingestion(db, ingestion_id)


def get_customer_ingestions_by_ids(
    db: Session, ingestion_ids: list[int]
) -> list[CustomerIngestion]:
    """Fetch ingestions by ID, in the order the IDs were given.

    Used for golden-record lineage, where order is contribution
    order and must survive the round trip -- a plain ``IN`` query
    returns rows in database order, so results are re-ordered in
    Python. IDs with no matching row are skipped (the caller
    reports them as missing); a repeated ID is returned once, at
    its first position. An empty input never touches the database.
    """
    unique_ids = list(dict.fromkeys(ingestion_ids))
    if not unique_ids:
        return []
    rows = db.execute(
        select(CustomerIngestion).where(CustomerIngestion.id.in_(unique_ids))
    ).scalars()
    by_id = {row.id: row for row in rows}
    return [by_id[i] for i in unique_ids if i in by_id]
