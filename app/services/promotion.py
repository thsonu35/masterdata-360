"""Promote an approved staging record to a golden record.

This is the orchestration layer between the pure survivorship
rules (``app.services.golden``) and persistence
(``app.repositories.golden``): check the record is approved, work
out which golden record it belongs to, merge its fields into
whatever that record already knows, and upsert the result.

Re-promoting the same ingestion is safe: the merge finds no
changed fields and the repository does not duplicate the lineage
entry, so a steward retrying after a timeout cannot corrupt the
golden record.
"""

from app.repositories.golden import get_golden_by_key, upsert_golden_record
from app.services.golden import GOLDEN_FIELDS, ensure_promotable, golden_key_for, merge_customer
from sqlalchemy.orm import Session


def promote_ingestion(db: Session, ingestion, promoted_by: str) -> dict:
    """Promote one approved ingestion; return the promotion outcome.

    ``ingestion`` is a stored staging record (anything with ``id``,
    ``source_system``, ``source_record_id``, ``processing_status``
    and ``raw_payload``). Raises
    :class:`~app.services.golden.PromotionNotAllowedError` when the
    record is not ``approved`` -- the API layer maps that to 409.

    Returns a dict with the persisted ``golden_record``, whether
    this promotion ``created`` it, the ``changed_fields`` the merge
    applied, and the ``golden_key`` the customer was matched on.
    """
    ensure_promotable(ingestion.processing_status)

    customer = {}
    if isinstance(ingestion.raw_payload, dict):
        raw_customer = ingestion.raw_payload.get("customer")
        if isinstance(raw_customer, dict):
            customer = raw_customer

    golden_key = golden_key_for(
        customer,
        ingestion.source_system,
        ingestion.source_record_id,
    )

    existing = get_golden_by_key(db, golden_key)
    existing_values = (
        {field: getattr(existing, field) for field in GOLDEN_FIELDS}
        if existing is not None
        else None
    )
    merged = merge_customer(
        existing_values,
        customer,
        ingestion_id=ingestion.id,
        existing_field_sources=existing.field_sources if existing is not None else None,
    )

    record, created = upsert_golden_record(
        db,
        golden_key=golden_key,
        values=merged["values"],
        field_sources=merged["field_sources"],
        ingestion_id=ingestion.id,
        promoted_by=promoted_by,
    )
    return {
        "golden_record": record,
        "created": created,
        "changed_fields": merged["changed_fields"],
        "golden_key": golden_key,
    }
