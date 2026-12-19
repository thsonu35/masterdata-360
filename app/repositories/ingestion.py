from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.ingestion import CustomerIngestion
from app.schemas.ingestion import CustomerIngestionRequest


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
            .on_conflict_do_nothing(
                constraint="uq_customer_source_record"
            )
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

def get_customer_ingestion(
    db: Session, ingestion_id: int
) -> CustomerIngestion | None:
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
        conditions.append(
            CustomerIngestion.processing_status == processing_status
        )

    total = db.execute(
        select(func.count())
        .select_from(CustomerIngestion)
        .where(*conditions)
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

    total = db.execute(
        select(func.count()).select_from(CustomerIngestion)
    ).scalar_one()
    return {
        "total": total,
        "by_quality_status": counts_by(CustomerIngestion.quality_status),
        "by_processing_status": counts_by(CustomerIngestion.processing_status),
        "by_source_system": counts_by(CustomerIngestion.source_system),
    }
