from datetime import datetime
from typing import Annotated, Literal

from app.services.data_quality import normalize_city, normalize_customer_name
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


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


class PromoteRequest(BaseModel):
    """A steward promoting an approved record to a golden record.

    ``promoted_by`` is required so every promotion is attributable,
    mirroring ``reviewed_by`` on approval actions; it is a plain
    name/identifier until per-user authentication lands.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    promoted_by: str = Field(min_length=2, max_length=100)


class GoldenRecordResponse(BaseModel):
    """The single trusted version of a customer, with its lineage.

    ``source_ingestion_ids`` lists every staging record that has
    contributed to this golden record and ``field_sources`` maps
    each field to the ingestion that supplied its current value, so
    a steward can always answer "where did this value come from?".
    ``version`` counts promotions applied.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    golden_key: str
    customer_name: str
    email: str | None = None
    phone: str | None = None
    city: str | None = None
    country: str | None = None
    gst_number: str | None = None
    customer_type: str
    source_ingestion_ids: list[int] = Field(default_factory=list)
    field_sources: dict[str, int] = Field(default_factory=dict)
    version: int
    promoted_by: str | None = None
    created_at: datetime
    updated_at: datetime


class PromotionResponse(BaseModel):
    """Outcome of promoting one approved ingestion.

    ``created`` is True when this promotion created the golden
    record and False when it merged into an existing one;
    ``changed_fields`` names the fields this promotion actually
    changed (empty when re-promoting an unchanged record).
    """

    ingestion_id: int
    golden_record_id: int
    golden_key: str
    created: bool
    changed_fields: list[str] = Field(default_factory=list)
    version: int


class GoldenRecordListResponse(BaseModel):
    """One page of golden records from the list/search endpoint.

    ``total`` counts the whole filtered result set, not just this
    page, so a client can render page controls from
    ``total``/``limit``/``offset`` alone -- the same contract as
    :class:`CustomerIngestionListResponse`.
    """

    items: list[GoldenRecordResponse]
    total: int
    limit: int
    offset: int


class GoldenRecordStatsResponse(BaseModel):
    """Aggregate view of the golden-record table.

    Beyond the total and the customer-type/city/country
    breakdowns, the ``with_*`` counts show identity coverage -- how
    many golden records carry an email, phone or GSTIN -- and
    ``multi_source`` counts records merged from more than one
    staging ingestion, i.e. where deduplication actually happened.
    ``total_promotions`` sums ``version`` across records.
    """

    total: int
    by_customer_type: dict[str, int] = Field(default_factory=dict)
    by_city: dict[str, int] = Field(default_factory=dict)
    by_country: dict[str, int] = Field(default_factory=dict)
    with_email: int = 0
    with_phone: int = 0
    with_gst_number: int = 0
    multi_source: int = 0
    total_promotions: int = 0


class BulkPromoteRequest(PromoteRequest):
    """A batch of approved records to promote in one request.

    ``ingestion_ids`` are promoted in the order given, each
    independently: one missing or unapproved record never blocks
    the rest, and an ID repeated in the same batch is promoted
    only once (later occurrences come back as ``duplicate``).
    ``promoted_by`` is inherited from :class:`PromoteRequest` so
    every promotion in the batch stays attributable.
    """

    ingestion_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1)


class BulkPromotionResult(BaseModel):
    """Outcome of one record in a bulk promotion, by batch position.

    ``status`` is ``promoted`` (with the golden-record fields
    filled in, mirroring :class:`PromotionResponse`),
    ``not_found``, ``not_approved`` (``processing_status`` names
    the record's current status), ``duplicate`` (the ID already
    appeared earlier in this batch) or ``failed`` (a database
    error on that record alone). Non-promoted results carry a
    human-readable ``error``.
    """

    index: int
    ingestion_id: int
    status: Literal["promoted", "not_found", "not_approved", "duplicate", "failed"]
    processing_status: str | None = None
    golden_record_id: int | None = None
    golden_key: str | None = None
    created: bool | None = None
    changed_fields: list[str] = Field(default_factory=list)
    version: int | None = None
    error: str | None = None


class BulkPromotionResponse(BaseModel):
    """Per-record results plus summary counts for a bulk promotion.

    The counts always add up: ``promoted + not_found +
    not_approved + duplicate + failed == total == len(results)``,
    the same contract as :class:`BulkIngestionResponse`.
    """

    total: int
    promoted: int
    not_found: int
    not_approved: int
    duplicate: int
    failed: int
    results: list[BulkPromotionResult] = Field(default_factory=list)


class TimelineSourceIngestion(BaseModel):
    """One staging record that contributed to a golden record.

    ``position`` is the record's place in the golden record's
    lineage (1 = first contributor), ``supplied_fields`` names the
    golden fields whose current value came from this ingestion
    (the reverse of ``field_sources``), and ``found`` is False
    when the lineage names an ingestion that no longer exists --
    reported, never silently dropped, so a steward sees the gap.
    """

    ingestion_id: int
    position: int
    found: bool = True
    source_system: str | None = None
    source_record_id: str | None = None
    processing_status: str | None = None
    quality_status: str | None = None
    supplied_fields: list[str] = Field(default_factory=list)
    reviewed_by: str | None = None
    review_note: str | None = None
    received_at: datetime | None = None
    reviewed_at: datetime | None = None


class TimelineEvent(BaseModel):
    """One dated moment in a golden record's history.

    ``event_type`` is ``ingestion_received``,
    ``ingestion_reviewed``, ``golden_created`` or
    ``golden_updated``; ``actor`` is the steward/source system
    where known. Events are derived only from timestamps the
    system actually stores -- no per-promotion history is
    invented beyond ``golden_created``/``golden_updated``.
    """

    event_type: Literal[
        "ingestion_received",
        "ingestion_reviewed",
        "golden_created",
        "golden_updated",
    ]
    occurred_at: datetime
    ingestion_id: int | None = None
    actor: str | None = None
    detail: str


class GoldenTimelineResponse(BaseModel):
    """Lineage detail for one golden record: sources plus events.

    ``sources`` follows lineage order (contribution order);
    ``events`` is chronological. ``source_count`` counts lineage
    entries, ``missing_source_count`` those whose staging record
    could not be found.
    """

    golden_record: GoldenRecordResponse
    sources: list[TimelineSourceIngestion] = Field(default_factory=list)
    events: list[TimelineEvent] = Field(default_factory=list)
    source_count: int = 0
    missing_source_count: int = 0
