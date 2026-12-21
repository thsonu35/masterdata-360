import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.dependencies import get_db, get_write_db
from app.repositories.ingestion import (
    get_customer_ingestion,
    get_ingestion_stats,
    list_customer_ingestions,
    save_customer_ingestion,
    set_processing_status,
)
from app.schemas.ingestion import (
    CustomerIngestionRequest,
    CustomerIngestionDetail,
    CustomerIngestionListResponse,
    CustomerIngestionResponse,
    DuplicateCheckResponse,
    IngestionStatsResponse,
)
from app.services.duplicates import find_duplicates
from app.services.ingestion import validate_customer_data

logger = logging.getLogger("app.ingestion")

router = APIRouter(
    prefix="/ingestion",
    tags=["Customer Ingestion"],
)


@router.post(
    "/customers",
    status_code=status.HTTP_201_CREATED,
    response_model=CustomerIngestionResponse,
)
def ingest_customer(
    request: CustomerIngestionRequest,
    db: Session = Depends(get_write_db),
):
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
            if any(
                d["classification"] == "probable" for d in duplicates
            ):
                processing_status = "duplicate_review"
                set_processing_status(
                    db, result["ingestion_id"], processing_status
                )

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
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database operation failed",
        )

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
