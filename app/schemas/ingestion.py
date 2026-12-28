from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.services.data_quality import normalize_city, normalize_customer_name


class CustomerPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    customer_name: str = Field(min_length=2, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    gst_number: str | None = Field(default=None, max_length=20)
    customer_type: Literal["business", "individual"]

    # Canonicalise display values at the boundary so the stored
    # payload, duplicate checks and reporting all see one spelling
    # (e.g. "BANGALORE" -> "Bengaluru"). See services/data_quality.
    @field_validator("customer_name", mode="after")
    @classmethod
    def _normalise_name(cls, value: str) -> str:
        return normalize_customer_name(value) or value

    @field_validator("city", mode="after")
    @classmethod
    def _normalise_city(cls, value: str | None) -> str | None:
        return normalize_city(value)


class CustomerIngestionRequest(BaseModel):
    source_system: str = Field(min_length=2, max_length=100)
    source_record_id: str = Field(min_length=1, max_length=100)
    customer: CustomerPayload

class ValidationWarning(BaseModel):
    field: str
    message: str
    severity: str = "warning"


class DuplicateMatch(BaseModel):
    """One record that may be the same customer as another."""

    ingestion_id: int
    source_system: str
    source_record_id: str
    score: int
    classification: Literal["probable", "possible"]
    matched_fields: list[str] = Field(default_factory=list)


class CustomerIngestionResponse(BaseModel):
    """Response returned after a customer record is ingested."""

    status: Literal["created", "already_exists"]
    message: str
    ingestion_id: int
    source_system: str
    quality_status: str
    processing_status: str = "validated"
    warnings: list[ValidationWarning] = Field(default_factory=list)
    duplicates: list[DuplicateMatch] = Field(default_factory=list)


class CustomerIngestionDetail(BaseModel):
    """A stored ingestion record as returned by the read endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    source_system: str
    source_record_id: str
    raw_payload: dict
    quality_status: str
    processing_status: str
    validation_warnings: list[ValidationWarning] = Field(default_factory=list)
    received_at: datetime
    processed_at: datetime | None = None
    reviewed_by: str | None = None
    review_note: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CustomerIngestionListResponse(BaseModel):
    items: list[CustomerIngestionDetail]
    total: int
    limit: int
    offset: int


class IngestionStatsResponse(BaseModel):
    """Aggregate counts across all ingested customer records."""

    total: int
    by_quality_status: dict[str, int] = Field(default_factory=dict)
    by_processing_status: dict[str, int] = Field(default_factory=dict)
    by_source_system: dict[str, int] = Field(default_factory=dict)



class DuplicateCheckResponse(BaseModel):
    """Duplicate candidates for one ingestion, best match first."""

    ingestion_id: int
    duplicates: list[DuplicateMatch] = Field(default_factory=list)


class ApprovalActionRequest(BaseModel):
    """A steward action on a staged record.

    ``reviewed_by`` is required so every decision is attributable;
    it is a plain name/identifier until per-user authentication
    lands. ``note`` is optional for submit/approve -- rejection uses
    its own schema below because a reason is mandatory there.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    reviewed_by: str = Field(min_length=2, max_length=100)
    note: str | None = Field(default=None, max_length=1000)


class RejectRequest(ApprovalActionRequest):
    """Rejection must say why, so the source system can fix the data."""

    note: str = Field(min_length=3, max_length=1000)


class ApprovalResponse(BaseModel):
    """Result of a submit / approve / reject action."""

    ingestion_id: int
    action: Literal["submit", "approve", "reject"]
    previous_status: str
    processing_status: str
    reviewed_by: str
    review_note: str | None = None
    reviewed_at: datetime | None = None


class BulkIngestionRequest(BaseModel):
    """A batch of customer records to ingest in one request.

    ``records`` is deliberately untyped at this layer: each entry is
    validated individually by the bulk service so one malformed
    record is reported in its own result instead of rejecting the
    whole batch with a single 422. Entries should have the same
    shape as :class:`CustomerIngestionRequest`.
    """

    records: list = Field(min_length=1)


class BulkRecordError(BaseModel):
    """One validation problem on one record in a bulk request."""

    field: str
    message: str


class BulkRecordResult(BaseModel):
    """Outcome of one record, identified by its position in the batch."""

    index: int
    status: Literal["created", "already_exists", "rejected", "failed"]
    source_system: str | None = None
    source_record_id: str | None = None
    ingestion_id: int | None = None
    quality_status: str | None = None
    processing_status: str | None = None
    warnings: list[ValidationWarning] = Field(default_factory=list)
    duplicates: list[DuplicateMatch] = Field(default_factory=list)
    errors: list[BulkRecordError] = Field(default_factory=list)


class BulkIngestionResponse(BaseModel):
    """Per-record results plus summary counts for a bulk request.

    The counts always add up: ``created + already_exists +
    rejected + failed == total == len(results)``.
    """

    total: int
    created: int
    already_exists: int
    rejected: int
    failed: int
    results: list[BulkRecordResult] = Field(default_factory=list)
