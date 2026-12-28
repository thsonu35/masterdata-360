"""Database access for golden records (``mdm_golden`` schema).

The write path is a single upsert keyed on the unique
``golden_key``: the first promotion of a customer inserts the row,
later promotions update that same row in place, so there is never
more than one golden record per customer even if two stewards
promote at the same moment.
"""

from app.models.golden import CustomerGoldenRecord
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session


def get_golden_by_key(db: Session, golden_key: str) -> CustomerGoldenRecord | None:
    """Fetch the golden record for an identity key, if one exists."""
    return db.execute(
        select(CustomerGoldenRecord).where(CustomerGoldenRecord.golden_key == golden_key)
    ).scalar_one_or_none()


def get_golden_record(db: Session, golden_record_id: int) -> CustomerGoldenRecord | None:
    """Fetch one golden record by primary key."""
    return db.execute(
        select(CustomerGoldenRecord).where(CustomerGoldenRecord.id == golden_record_id)
    ).scalar_one_or_none()


def upsert_golden_record(
    db: Session,
    *,
    golden_key: str,
    values: dict,
    field_sources: dict,
    ingestion_id: int,
    promoted_by: str,
) -> tuple[CustomerGoldenRecord, bool]:
    """Insert or update the golden record for ``golden_key``.

    ``values``/``field_sources`` are the already-merged survivorship
    result (see ``app.services.golden.merge_customer``); this layer
    only persists them. Lineage (``source_ingestion_ids``) is
    appended in SQL -- only when the ingestion is not already
    listed -- so re-promoting the same record never duplicates its
    lineage entry and concurrent promotions cannot lose each
    other's. ``version`` starts at 1 on insert and increments on
    every conflict update, counting promotions applied.

    Returns ``(record, created)`` where ``created`` is True when
    this promotion created the golden record. The existence read
    that decides ``created`` runs in the same transaction as the
    upsert; the upsert itself is atomic, so a concurrent first
    promotion still lands on one row either way.
    """
    try:
        created = get_golden_by_key(db, golden_key) is None

        lineage = CustomerGoldenRecord.source_ingestion_ids
        this_ingestion = func.jsonb_build_array(ingestion_id)
        statement = (
            insert(CustomerGoldenRecord)
            .values(
                golden_key=golden_key,
                source_ingestion_ids=[ingestion_id],
                field_sources=field_sources,
                version=1,
                promoted_by=promoted_by,
                **values,
            )
            .on_conflict_do_update(
                constraint="uq_golden_record_key",
                set_={
                    **values,
                    "field_sources": field_sources,
                    # Append lineage only if absent: jsonb array
                    # containment (@>) guards the concatenation (||).
                    "source_ingestion_ids": case(
                        (lineage.op("@>")(this_ingestion), lineage),
                        else_=lineage.op("||")(this_ingestion),
                    ),
                    "version": CustomerGoldenRecord.version + 1,
                    "promoted_by": promoted_by,
                    "updated_at": func.now(),
                },
            )
            .returning(CustomerGoldenRecord.id)
        )
        record_id = db.execute(statement).scalar_one()
        db.commit()
    except Exception:
        db.rollback()
        raise
    # expire_on_commit may leave the identity map stale; re-read so
    # callers see the committed values, lineage and version.
    db.expire_all()
    record = get_golden_record(db, record_id)
    return record, created
