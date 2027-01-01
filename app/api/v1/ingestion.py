import logging
from datetime import UTC, datetime
from typing import Literal

from app.core.config import settings
from app.core.security import require_api_key, require_source_match
from app.database.dependencies import get_db, get_write_db
from app.repositories.golden import (
    export_golden_records,
    get_golden_record,
    get_golden_stats,
    list_golden_records,
)
from app.repositories.ingestion import (
    apply_approval_transition,
    get_customer_ingestion,
    get_customer_ingestions_by_ids,
    get_ingestion_stats,
    list_customer_ingestions,
    save_customer_ingestion,
    set_processing_status,
)
from app.schemas.ingestion import (
    ApprovalActionRequest,
    ApprovalResponse,
    BulkIngestionRequest,
    BulkIngestionResponse,
    BulkPromoteRequest,
    BulkPromotionResponse,
    CustomerIngestionDetail,
    CustomerIngestionListResponse,
    CustomerIngestionRequest,
    CustomerIngestionResponse,
    DuplicateCheckResponse,
    GoldenRecordListResponse,
    GoldenRecordResponse,
    GoldenRecordStatsResponse,
    GoldenTimelineResponse,
    IngestionStatsResponse,
    PromoteRequest,
    PromotionResponse,
    RejectRequest,
)
from app.services.approval import (
    ALLOWED_FROM,
    InvalidTransitionError,
    validate_transition,
)
from app.services.bulk import BulkTooLargeError, process_bulk_ingestion
from app.services.bulk_promotion import (
    BulkPromotionTooLargeError,
    process_bulk_promotion,
)
from app.services.duplicates import find_duplicates
from app.services.golden import PromotionNotAllowedError
from app.services.golden_export import records_to_csv, records_to_json
from app.services.ingestion import validate_customer_data
from app.services.promotion import promote_ingestion
from app.services.timeline import build_timeline
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger("app.ingestion")

router = APIRouter(
    prefix="/ingestion",
    tags=["Customer Ingestion"],
    # Every ingestion endpoint needs a valid per-source-system API
    # key when keys are configured (see app/core/security.py).
    # Root, /health, /ready and /metrics stay public so
    # orchestrators and Prometheus can probe them.
    dependencies=[Depends(require_api_key)],
)


@router.post(
    "/customers",
    status_code=status.HTTP_201_CREATED,
    response_model=CustomerIngestionResponse,
)
def ingest_customer(
    request: CustomerIngestionRequest,
    db: Session = Depends(get_write_db),
    authenticated_source: str | None = Depends(require_api_key),
):
    # A key may only write records for its own source system.
    require_source_match(authenticated_source, request.source_system)
    try:
        validation_result = validate_customer_data(request)

        result = save_customer_ingestion(
            db=db,
            request=request,
            validation_result=validation_result,
        )

        # A freshly created record that probably duplicates an
        # existing customer goes to duplicate_review instead of
        # straight through; possible matches are only reported.
        duplicates = []
        processing_status = "validated"
        if result["created"]:
            stored = get_customer_ingestion(db, result["ingestion_id"])
            if stored is not None:
                duplicates = find_duplicates(db, stored)
            if any(d["classification"] == "probable" for d in duplicates):
                processing_status = "duplicate_review"
                set_processing_status(db, result["ingestion_id"], processing_status)

        logger.info(
            "customer ingestion %s (quality=%s, warnings=%d)",
            "created" if result["created"] else "already_exists",
            validation_result["quality_status"],
            len(validation_result["warnings"]),
            extra={
                "source_system": request.source_system,
                "ingestion_id": result["ingestion_id"],
            },
        )

        return {
            "status": "created" if result["created"] else "already_exists",
            "message": result["message"],
            "ingestion_id": result["ingestion_id"],
            "source_system": request.source_system,
            "quality_status": validation_result["quality_status"],
            "processing_status": processing_status,
            "warnings": validation_result["warnings"],
            "duplicates": duplicates,
        }

    except SQLAlchemyError:
        logger.exception(
            "database operation failed during ingestion",
            extra={"source_system": request.source_system},
        )
        # DB error already logged above; keep the client detail generic.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database operation failed",
        ) from None


@router.post(
    "/customers/bulk",
    response_model=BulkIngestionResponse,
)
def ingest_customers_bulk(
    request: BulkIngestionRequest,
    db: Session = Depends(get_write_db),
    authenticated_source: str | None = Depends(require_api_key),
):
    """Ingest a batch of customer records with per-record results.

    Not all-or-nothing: valid records are stored even when others
    in the batch are rejected, and re-sending a batch reports
    ``already_exists`` instead of duplicating records. The batch
    size is capped by ``BULK_INGESTION_MAX_RECORDS``; an oversized
    batch is refused whole with 413 before anything is written.
    Always answers 200 for a processed batch -- inspect the summary
    counts and per-record results. See docs/bulk-ingestion.md.
    """
    try:
        return process_bulk_ingestion(
            db,
            request.records,
            authenticated_source=authenticated_source,
            max_records=settings.BULK_INGESTION_MAX_RECORDS,
        )
    except BulkTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc


@router.get(
    "/customers/{ingestion_id}",
    response_model=CustomerIngestionDetail,
)
def get_ingestion(
    ingestion_id: int,
    db: Session = Depends(get_db),
):
    ingestion = get_customer_ingestion(db, ingestion_id)
    if ingestion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer ingestion not found",
        )
    return ingestion


@router.get(
    "/customers",
    response_model=CustomerIngestionListResponse,
)
def list_ingestions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    source_system: str | None = Query(default=None, min_length=2, max_length=100),
    quality_status: Literal["pending", "passed", "warning", "failed"] | None = None,
    processing_status: Literal[
        "received",
        "validated",
        "duplicate_review",
        "pending_approval",
        "approved",
        "rejected",
        "failed",
    ]
    | None = None,
    db: Session = Depends(get_db),
):
    items, total = list_customer_ingestions(
        db,
        limit=limit,
        offset=offset,
        source_system=source_system,
        quality_status=quality_status,
        processing_status=processing_status,
    )
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get(
    "/stats",
    response_model=IngestionStatsResponse,
)
def ingestion_stats(
    db: Session = Depends(get_db),
):
    """Counts by quality status, processing status and source system."""
    return get_ingestion_stats(db)


@router.get(
    "/customers/{ingestion_id}/duplicates",
    response_model=DuplicateCheckResponse,
)
def check_duplicates(
    ingestion_id: int,
    db: Session = Depends(get_db),
):
    """Records that look like the same customer as this one.

    Matches on normalised email, phone and GSTIN inside the stored
    payloads; each candidate carries a score and the fields that
    matched. Nothing is merged -- this only surfaces candidates for
    review.
    """
    ingestion = get_customer_ingestion(db, ingestion_id)
    if ingestion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer ingestion not found",
        )
    return {
        "ingestion_id": ingestion_id,
        "duplicates": find_duplicates(db, ingestion),
    }


def _approval_action(
    ingestion_id: int,
    action: str,
    request: ApprovalActionRequest,
    db: Session,
) -> dict:
    """Shared submit/approve/reject flow.

    404 when the record does not exist, 409 when its current status
    does not allow the action (including losing a race against
    another steward between the read and the guarded update).
    """
    ingestion = get_customer_ingestion(db, ingestion_id)
    if ingestion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer ingestion not found",
        )
    previous_status = ingestion.processing_status
    try:
        target_status = validate_transition(action, previous_status)
    except InvalidTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    try:
        updated = apply_approval_transition(
            db,
            ingestion_id,
            allowed_from=ALLOWED_FROM[action],
            target_status=target_status,
            reviewed_by=request.reviewed_by,
            review_note=request.note,
        )
    except SQLAlchemyError:
        logger.exception(
            "database operation failed during %s",
            action,
            extra={"ingestion_id": ingestion_id},
        )
        # DB error already logged above; keep the client detail generic.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database operation failed",
        ) from None
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"cannot {action} a record in status '{previous_status}'; it changed concurrently"
            ),
        )
    logger.info(
        "ingestion %s: %s -> %s by %s",
        action,
        previous_status,
        target_status,
        request.reviewed_by,
        extra={"ingestion_id": ingestion_id},
    )
    return {
        "ingestion_id": ingestion_id,
        "action": action,
        "previous_status": previous_status,
        "processing_status": updated.processing_status,
        "reviewed_by": updated.reviewed_by,
        "review_note": updated.review_note,
        "reviewed_at": updated.reviewed_at,
    }


@router.post(
    "/customers/{ingestion_id}/submit-approval",
    response_model=ApprovalResponse,
)
def submit_for_approval(
    ingestion_id: int,
    request: ApprovalActionRequest,
    db: Session = Depends(get_write_db),
):
    """Send a validated / duplicate-review / rejected record to a steward."""
    return _approval_action(ingestion_id, "submit", request, db)


@router.post(
    "/customers/{ingestion_id}/approve",
    response_model=ApprovalResponse,
)
def approve_ingestion(
    ingestion_id: int,
    request: ApprovalActionRequest,
    db: Session = Depends(get_write_db),
):
    """Approve a record for promotion to the golden record."""
    return _approval_action(ingestion_id, "approve", request, db)


@router.post(
    "/customers/{ingestion_id}/reject",
    response_model=ApprovalResponse,
)
def reject_ingestion(
    ingestion_id: int,
    request: RejectRequest,
    db: Session = Depends(get_write_db),
):
    """Reject a record; ``note`` (the reason) is required."""
    return _approval_action(ingestion_id, "reject", request, db)


@router.post(
    "/customers/{ingestion_id}/promote",
    response_model=PromotionResponse,
)
def promote_customer(
    ingestion_id: int,
    request: PromoteRequest,
    db: Session = Depends(get_write_db),
):
    """Promote an approved record into its golden record.

    Creates the golden record on first promotion and merges into
    the existing one afterwards (most recent approved value wins,
    empty values never overwrite). Only ``approved`` records can be
    promoted -- anything else is a 409 naming the current status.
    Re-promoting the same record is safe: it changes no fields and
    does not duplicate lineage. See docs/golden-record.md.
    """
    ingestion = get_customer_ingestion(db, ingestion_id)
    if ingestion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer ingestion not found",
        )
    try:
        result = promote_ingestion(db, ingestion, promoted_by=request.promoted_by)
    except PromotionNotAllowedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError:
        logger.exception(
            "database operation failed during promotion",
            extra={"ingestion_id": ingestion_id},
        )
        # DB error already logged above; keep the client detail generic.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database operation failed",
        ) from None
    record = result["golden_record"]
    logger.info(
        "ingestion %s promoted to golden record %s (%s, changed=%s) by %s",
        ingestion_id,
        record.id,
        "created" if result["created"] else "merged",
        ",".join(result["changed_fields"]) or "none",
        request.promoted_by,
        extra={"ingestion_id": ingestion_id},
    )
    return {
        "ingestion_id": ingestion_id,
        "golden_record_id": record.id,
        "golden_key": result["golden_key"],
        "created": result["created"],
        "changed_fields": result["changed_fields"],
        "version": record.version,
    }


@router.post(
    "/customers/promote-bulk",
    response_model=BulkPromotionResponse,
)
def promote_customers_bulk(
    request: BulkPromoteRequest,
    db: Session = Depends(get_write_db),
):
    """Promote a batch of approved records with per-record results.

    Not all-or-nothing: approved records are promoted even when
    others in the batch are missing or not approved yet, and an
    ID repeated in the batch is promoted only once. The batch
    size is capped by ``BULK_PROMOTION_MAX_RECORDS``; an
    oversized batch is refused whole with 413 before anything
    is written. Always answers 200 for a processed batch --
    inspect the summary counts and per-record results.
    See docs/golden-record.md.
    """
    try:
        return process_bulk_promotion(
            db,
            request.ingestion_ids,
            promoted_by=request.promoted_by,
            max_records=settings.BULK_PROMOTION_MAX_RECORDS,
        )
    except BulkPromotionTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc


@router.get(
    "/golden-records",
    response_model=GoldenRecordListResponse,
)
def list_golden(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, min_length=1, max_length=200),
    customer_type: Literal["business", "individual"] | None = None,
    city: str | None = Query(default=None, min_length=1, max_length=100),
    country: str | None = Query(default=None, min_length=1, max_length=100),
    sort: Literal["recent", "name", "version"] = "recent",
    db: Session = Depends(get_db),
):
    """List golden records, with free-text search and exact filters.

    ``search`` matches a case-insensitive substring of the name,
    email, phone, city, country, GSTIN or golden key -- what a
    steward would type to find one customer. ``customer_type``,
    ``city`` and ``country`` narrow further (city/country match
    exactly but case-insensitively). ``sort`` is ``recent``
    (most recently promoted/merged first, the default), ``name``
    (A-Z) or ``version`` (most promotions first). ``total`` counts
    the filtered set. See docs/golden-record.md.
    """
    items, total = list_golden_records(
        db,
        limit=limit,
        offset=offset,
        search=search,
        customer_type=customer_type,
        city=city,
        country=country,
        sort=sort,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/golden-records/export")
def export_golden(
    format: Literal["csv", "json"] = "csv",
    search: str | None = Query(default=None, min_length=1, max_length=200),
    customer_type: Literal["business", "individual"] | None = None,
    city: str | None = Query(default=None, min_length=1, max_length=100),
    country: str | None = Query(default=None, min_length=1, max_length=100),
    sort: Literal["recent", "name", "version"] = "recent",
    db: Session = Depends(get_db),
):
    """Download golden records as a CSV or JSON file.

    Takes the same ``search``/filters/``sort`` as the list
    endpoint, so the file contains exactly the set the steward
    was looking at. The file is capped at
    ``GOLDEN_EXPORT_MAX_RECORDS`` records; ``X-Export-Count``,
    ``X-Export-Total`` and ``X-Export-Truncated`` headers say how
    many records the file holds, how many matched, and whether
    the cap cut it short. Defined before
    ``/golden-records/{golden_record_id}`` so the literal
    ``export`` segment is never parsed as a record ID.
    See docs/golden-record.md.
    """
    items, total = export_golden_records(
        db,
        max_records=settings.GOLDEN_EXPORT_MAX_RECORDS,
        search=search,
        customer_type=customer_type,
        city=city,
        country=country,
        sort=sort,
    )
    if format == "json":
        content, media_type = records_to_json(items), "application/json"
    else:
        content, media_type = records_to_csv(items), "text/csv"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    logger.info(
        "golden-record export: format=%s count=%d total=%d",
        format,
        len(items),
        total,
    )
    return Response(
        content=content,
        media_type=f"{media_type}; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="golden-records-{stamp}.{format}"',
            "X-Export-Count": str(len(items)),
            "X-Export-Total": str(total),
            "X-Export-Truncated": "true" if total > len(items) else "false",
        },
    )


@router.get(
    "/golden-records/stats",
    response_model=GoldenRecordStatsResponse,
)
def golden_stats(
    db: Session = Depends(get_db),
):
    """Golden-record totals, breakdowns and identity coverage.

    Defined before ``/golden-records/{golden_record_id}`` so the
    literal ``stats`` segment is never parsed as a record ID.
    """
    return get_golden_stats(db)


@router.get(
    "/golden-records/{golden_record_id}",
    response_model=GoldenRecordResponse,
)
def get_golden(
    golden_record_id: int,
    db: Session = Depends(get_db),
):
    """Fetch one golden record, including lineage and field sources."""
    record = get_golden_record(db, golden_record_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Golden record not found",
        )
    return record


@router.get(
    "/golden-records/{golden_record_id}/timeline",
    response_model=GoldenTimelineResponse,
)
def golden_timeline(
    golden_record_id: int,
    db: Session = Depends(get_db),
):
    """Lineage detail for one golden record: sources plus events.

    Joins the golden record back to every staging ingestion in
    its lineage (contribution order, with the fields each source
    currently supplies) and derives a chronological event list
    from stored timestamps. A lineage ID whose staging record is
    gone is reported with ``found=false``, never dropped.
    See docs/golden-record.md.
    """
    record = get_golden_record(db, golden_record_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Golden record not found",
        )
    ingestions = get_customer_ingestions_by_ids(
        db, list(record.source_ingestion_ids or [])
    )
    return build_timeline(record, ingestions)
