"""Golden-record identity and survivorship rules.

Promotion turns an approved staging record into (or merges it into)
the single trusted version of a customer. Two decisions decide how
that works, and both live here as pure logic -- no database, no
HTTP -- so they can be unit-tested directly and reused by the
promotion service:

- **Identity** (:func:`golden_key_for`): which golden record does
  this customer belong to? The strongest normalised identity field
  wins -- GSTIN, then email, then phone -- reusing the duplicate
  detection normalisers so "the same customer" means the same thing
  everywhere. A record with no usable identity field falls back to
  its source identity, so it still promotes exactly once instead of
  colliding with every other identity-less record.
- **Survivorship** (:func:`merge_customer`): when a newly approved
  record meets an existing golden record, the most recent approved
  value wins field by field -- but an empty incoming value never
  erases a known one, because a source that simply did not send a
  city has not told us the customer moved.
"""

from typing import Any

from app.services.duplicates import normalize_email, normalize_gstin, normalize_phone

# Customer fields carried on the golden record, in model order.
GOLDEN_FIELDS = (
    "customer_name",
    "email",
    "phone",
    "city",
    "country",
    "gst_number",
    "customer_type",
)


class PromotionNotAllowedError(ValueError):
    """Raised when a record that is not ``approved`` is promoted."""

    def __init__(self, current_status: str) -> None:
        self.current_status = current_status
        super().__init__(
            f"cannot promote a record in status '{current_status}'; "
            "only 'approved' records can be promoted to a golden record"
        )


def ensure_promotable(processing_status: str) -> None:
    """Raise PromotionNotAllowedError unless the record is approved.

    Approval is the trust boundary: validation and duplicate checks
    only flag problems, a steward's approval is what makes a record
    eligible to become the version downstream systems read.
    """
    if processing_status != "approved":
        raise PromotionNotAllowedError(processing_status)


def golden_key_for(customer: dict, source_system: str, source_record_id: str) -> str:
    """Return the golden-record identity key for a customer payload.

    Priority is GSTIN (identifies one business), then email, then
    phone, each normalised exactly as duplicate detection normalises
    them, so formatting differences never split one customer across
    two golden records. With no usable identity field the source
    identity is the key: re-promoting that source record updates its
    own golden record, and two different identity-less records never
    merge by accident.
    """
    gstin = normalize_gstin(customer.get("gst_number"))
    if gstin:
        return f"gst:{gstin}"
    email = normalize_email(customer.get("email"))
    if email:
        return f"email:{email}"
    phone = normalize_phone(customer.get("phone"))
    if phone:
        return f"phone:{phone}"
    return f"source:{source_system}:{source_record_id}"


def _is_empty(value: Any) -> bool:
    """True for None and blank strings -- 'not sent', not a value."""
    return value is None or (isinstance(value, str) and not value.strip())


def merge_customer(
    existing: dict | None,
    incoming: dict,
    ingestion_id: int,
    existing_field_sources: dict | None = None,
) -> dict:
    """Merge an approved customer payload into golden-record values.

    Survivorship is most-recent-approved-wins, field by field: a
    non-empty incoming value replaces the existing one, while an
    empty/None/blank incoming value keeps whatever the golden record
    already knows. A value identical to the existing one is not a
    change and keeps its original source, so re-promoting the same
    record is a no-op rather than rewriting provenance.

    Returns a dict with ``values`` (the merged value for every
    golden field), ``field_sources`` (field -> ingestion_id that
    supplied the current value, preserving prior sources for kept
    fields) and ``changed_fields`` (sorted names whose value this
    merge actually changed).
    """
    existing = existing or {}
    prior_sources = existing_field_sources or {}

    values: dict[str, Any] = {}
    field_sources: dict[str, int] = {}
    changed_fields: list[str] = []

    for field in GOLDEN_FIELDS:
        current = existing.get(field)
        candidate = incoming.get(field)
        if _is_empty(candidate) or candidate == current:
            # Nothing new for this field: keep the value and whoever
            # originally supplied it.
            values[field] = current
            if field in prior_sources:
                field_sources[field] = prior_sources[field]
            continue
        values[field] = candidate
        field_sources[field] = ingestion_id
        changed_fields.append(field)

    return {
        "values": values,
        "field_sources": field_sources,
        "changed_fields": sorted(changed_fields),
    }
