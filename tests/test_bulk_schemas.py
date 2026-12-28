"""Bulk request/response schema shape."""

import pytest
from app.schemas.ingestion import (
    BulkIngestionRequest,
    BulkIngestionResponse,
    BulkRecordResult,
)
from pydantic import ValidationError


def test_bulk_request_requires_at_least_one_record():
    with pytest.raises(ValidationError):
        BulkIngestionRequest(records=[])


def test_bulk_request_accepts_untyped_records_for_per_record_validation():
    # Malformed entries pass this layer; the service rejects them
    # individually so the rest of the batch still goes through.
    request = BulkIngestionRequest(records=[{"anything": True}, 42])
    assert len(request.records) == 2


def test_bulk_result_defaults_are_empty_collections():
    result = BulkRecordResult(index=0, status="rejected")
    assert result.ingestion_id is None
    assert result.warnings == []
    assert result.duplicates == []
    assert result.errors == []


def test_bulk_response_carries_summary_counts():
    response = BulkIngestionResponse(
        total=2,
        created=1,
        already_exists=0,
        rejected=1,
        failed=0,
        results=[
            BulkRecordResult(index=0, status="created", ingestion_id=7),
            BulkRecordResult(index=1, status="rejected"),
        ],
    )
    assert response.created + response.rejected == response.total
