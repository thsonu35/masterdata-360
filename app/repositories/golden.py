"""Database access for golden records (``mdm_golden`` schema).

The write path is a single upsert keyed on the unique
``golden_key``: the first promotion of a customer inserts the row,
later promotions update that same row in place, so there is never
more than one golden record per customer even if two stewards
promote at the same moment.
"""

from app.models.golden import CustomerGoldenRecord
from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

# Columns a free-text search looks at: the fields a steward would
# type when hunting for one customer among the golden records.
SEARCH_COLUMNS = (
    CustomerGoldenRecord.customer_name,
    CustomerGoldenRecord.email,
    CustomerGoldenRecord.phone,
    CustomerGoldenRecord.city,
    CustomerGoldenRecord.country,
    CustomerGoldenRecord.gst_number,
    CustomerGoldenRecord.golden_key,
)

# Sort orders the list endpoint may offer. Every order ends with a
# unique tie-breaker so pagination is stable between requests.
SORT_ORDERS = {
    "recent": (CustomerGoldenRecord.updated_at.desc(), CustomerGoldenRecord.id.desc()),
    "name": (func.lower(CustomerGoldenRecord.customer_name), CustomerGoldenRecord.id),
    "version": (CustomerGoldenRecord.version.desc(), CustomerGoldenRecord.id.desc()),
}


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


def escape_like(term: str) -> str:
    """Escape ``term`` for use inside a LIKE/ILIKE pattern.

    Without this a steward searching for ``100%`` or ``a_b`` would
    silently match far more than they typed: ``%`` and ``_`` are
    wildcards, and the backslash is the escape character itself.
    Pair with ``escape="\\"`` on the ``ilike`` call.
    """
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def golden_filter_conditions(
    *,
    search: str | None = None,
    customer_type: str | None = None,
    city: str | None = None,
    country: str | None = None,
) -> list:
    """WHERE conditions shared by the list and export queries.

    ``search`` is a case-insensitive substring match across the
    customer's name, email, phone, city, country, GSTIN and golden
    key -- the fields a steward would type. ``customer_type`` is an
    exact match; ``city``/``country`` match exactly but
    case-insensitively, so ``pune`` finds the canonical ``Pune``
    stored at ingestion. Blank values are ignored, so an empty
    filter never silently narrows the result to nothing. Keeping
    this in one place guarantees an export contains exactly the
    set the list endpoint shows for the same parameters.
    """
    conditions = []
    if search is not None and search.strip():
        pattern = f"%{escape_like(search.strip())}%"
        conditions.append(or_(*(column.ilike(pattern, escape="\\") for column in SEARCH_COLUMNS)))
    if customer_type is not None:
        conditions.append(CustomerGoldenRecord.customer_type == customer_type)
    if city is not None and city.strip():
        conditions.append(func.lower(CustomerGoldenRecord.city) == city.strip().lower())
    if country is not None and country.strip():
        conditions.append(func.lower(CustomerGoldenRecord.country) == country.strip().lower())
    return conditions


def list_golden_records(
    db: Session,
    *,
    limit: int = 20,
    offset: int = 0,
    search: str | None = None,
    customer_type: str | None = None,
    city: str | None = None,
    country: str | None = None,
    sort: str = "recent",
) -> tuple[list[CustomerGoldenRecord], int]:
    """List golden records with search, exact filters and paging.

    Filters follow :func:`golden_filter_conditions`. The same
    conditions apply to the total count, so ``total`` always
    describes the filtered result set, not the whole table.
    ``sort`` must be a key of :data:`SORT_ORDERS`.
    """
    if sort not in SORT_ORDERS:
        raise ValueError(f"unknown golden-record sort: {sort!r}")

    conditions = golden_filter_conditions(
        search=search, customer_type=customer_type, city=city, country=country
    )

    total = db.execute(
        select(func.count()).select_from(CustomerGoldenRecord).where(*conditions)
    ).scalar_one()
    items = list(
        db.execute(
            select(CustomerGoldenRecord)
            .where(*conditions)
            .order_by(*SORT_ORDERS[sort])
            .limit(limit)
            .offset(offset)
        ).scalars()
    )
    return items, total


def export_golden_records(
    db: Session,
    *,
    max_records: int,
    search: str | None = None,
    customer_type: str | None = None,
    city: str | None = None,
    country: str | None = None,
    sort: str = "recent",
) -> tuple[list[CustomerGoldenRecord], int]:
    """Fetch up to ``max_records`` golden records for export.

    Same filters and sort orders as :func:`list_golden_records`
    (via :func:`golden_filter_conditions`), but no paging: an
    export is one file, so it is capped instead. Returns
    ``(items, total)`` where ``total`` counts the whole filtered
    set, letting the caller tell the steward when the file was
    truncated at the cap rather than silently dropping records.
    ``sort`` must be a key of :data:`SORT_ORDERS`.
    """
    if sort not in SORT_ORDERS:
        raise ValueError(f"unknown golden-record sort: {sort!r}")
    if max_records < 1:
        raise ValueError("max_records must be at least 1")

    conditions = golden_filter_conditions(
        search=search, customer_type=customer_type, city=city, country=country
    )
    total = db.execute(
        select(func.count()).select_from(CustomerGoldenRecord).where(*conditions)
    ).scalar_one()
    items = list(
        db.execute(
            select(CustomerGoldenRecord)
            .where(*conditions)
            .order_by(*SORT_ORDERS[sort])
            .limit(max_records)
        ).scalars()
    )
    return items, total


def get_golden_stats(db: Session) -> dict:
    """Aggregate golden-record counts for the stats endpoint.

    One aggregate query covers the total, identity coverage
    (``with_email``/``with_phone``/``with_gst_number`` count
    non-empty values), ``multi_source`` (records merged from more
    than one staging ingestion -- where deduplication actually
    happened) and ``total_promotions`` (summed ``version``). The
    customer-type/city/country breakdowns are separate grouped
    queries; records with no city/country are left out of those
    two breakdowns rather than reported under a null key.
    """

    def counts_by(column) -> dict[str, int]:
        rows = db.execute(
            select(column, func.count())
            .select_from(CustomerGoldenRecord)
            .where(column.is_not(None), column != "")
            .group_by(column)
            .order_by(func.count().desc(), column)
        ).all()
        return {value: count for value, count in rows}

    def present(column):
        return func.count(case((column.is_not(None) & (column != ""), 1)))

    lineage_length = func.jsonb_array_length(CustomerGoldenRecord.source_ingestion_ids)
    row = db.execute(
        select(
            func.count().label("total"),
            present(CustomerGoldenRecord.email).label("with_email"),
            present(CustomerGoldenRecord.phone).label("with_phone"),
            present(CustomerGoldenRecord.gst_number).label("with_gst_number"),
            func.count(case((lineage_length > 1, 1))).label("multi_source"),
            func.coalesce(func.sum(CustomerGoldenRecord.version), 0).label("total_promotions"),
        ).select_from(CustomerGoldenRecord)
    ).one()
    return {
        "total": row.total,
        "by_customer_type": counts_by(CustomerGoldenRecord.customer_type),
        "by_city": counts_by(CustomerGoldenRecord.city),
        "by_country": counts_by(CustomerGoldenRecord.country),
        "with_email": row.with_email,
        "with_phone": row.with_phone,
        "with_gst_number": row.with_gst_number,
        "multi_source": row.multi_source,
        "total_promotions": row.total_promotions,
    }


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
