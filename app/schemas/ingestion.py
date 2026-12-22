from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class CustomerPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    customer_name: str = Field(min_length=2, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    gst_number: str | None = Field(default=None, max_length=20)
    customer_type: Literal["business", "individual"]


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
