from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database.dependencies import get_write_db
from app.repositories.ingestion import save_customer_ingestion
from app.schemas.ingestion import (
    CustomerIngestionRequest,
    CustomerIngestionResponse,
)
from app.services.ingestion import validate_customer_data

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

        return {
            "status": "created" if result["created"] else "already_exists",
            "message": result["message"],
            "ingestion_id": result["ingestion_id"],
            "source_system": request.source_system,
            "quality_status": validation_result["quality_status"],
            "warnings": validation_result["warnings"],
        }

    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database operation failed",
        )