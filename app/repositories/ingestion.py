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
    db: Session, limit: int = 20, offset: int = 0
) -> tuple[list[CustomerIngestion], int]:
    total = db.execute(
        select(func.count()).select_from(CustomerIngestion)
    ).scalar_one()
    items = list(
        db.execute(
            select(CustomerIngestion)
            .order_by(CustomerIngestion.id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars()
    )
    return items, total
