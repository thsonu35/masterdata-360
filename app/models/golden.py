from datetime import datetime
from typing import Any

from app.database.base import Base
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class CustomerGoldenRecord(Base):
    """The single trusted version of a customer (the golden record).

    Approved staging records are promoted into this table, one row
    per real-world customer. ``golden_key`` is the normalised
    identity the row was matched on (``gst:<GSTIN>``,
    ``email:<address>``, ``phone:<mobile>`` or, when a record has no
    usable identity field, ``source:<system>:<record id>``), so
    re-promoting the same customer updates the same row instead of
    creating a second golden record.

    ``source_ingestion_ids`` keeps the lineage -- every staging
    record that has contributed to this row -- and
    ``field_sources`` records which ingestion supplied each field's
    current value, so a steward can always answer "where did this
    value come from?". ``version`` counts promotions applied.
    """

    __tablename__ = "customer_golden_record"
    __table_args__ = (
        UniqueConstraint("golden_key", name="uq_golden_record_key"),
        CheckConstraint(
            "customer_type IN ('business', 'individual')",
            name="chk_golden_customer_type",
        ),
        CheckConstraint("version >= 1", name="chk_golden_version_positive"),
        Index("ix_golden_record_email", "email"),
        Index("ix_golden_record_gst_number", "gst_number"),
        # Trigram GIN indexes backing the free-text search
        # (ILIKE '%term%' across SEARCH_COLUMNS in
        # app/repositories/golden.py; migration 0004). A leading
        # wildcard cannot use the B-tree indexes above, so each
        # searched column gets a gin_trgm_ops index the planner
        # can bitmap-OR together. Requires the pg_trgm extension,
        # which migration 0004 creates.
        Index(
            "ix_golden_record_name_trgm",
            "customer_name",
            postgresql_using="gin",
            postgresql_ops={"customer_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_golden_record_email_trgm",
            "email",
            postgresql_using="gin",
            postgresql_ops={"email": "gin_trgm_ops"},
        ),
        Index(
            "ix_golden_record_phone_trgm",
            "phone",
            postgresql_using="gin",
            postgresql_ops={"phone": "gin_trgm_ops"},
        ),
        Index(
            "ix_golden_record_city_trgm",
            "city",
            postgresql_using="gin",
            postgresql_ops={"city": "gin_trgm_ops"},
        ),
        Index(
            "ix_golden_record_country_trgm",
            "country",
            postgresql_using="gin",
            postgresql_ops={"country": "gin_trgm_ops"},
        ),
        Index(
            "ix_golden_record_gst_number_trgm",
            "gst_number",
            postgresql_using="gin",
            postgresql_ops={"gst_number": "gin_trgm_ops"},
        ),
        Index(
            "ix_golden_record_golden_key_trgm",
            "golden_key",
            postgresql_using="gin",
            postgresql_ops={"golden_key": "gin_trgm_ops"},
        ),
        # B-tree indexes for the exact filters and sort orders
        # (migration 0005). City/country are matched as
        # lower(column), so the indexes are on that expression;
        # the sort indexes mirror SORT_ORDERS in
        # app/repositories/golden.py, id tie-breaker included.
        # No customer_type index: two values, rarely chosen by
        # the planner, still paid for on every promotion.
        Index("ix_golden_record_city_lower", text("lower(city)")),
        Index("ix_golden_record_country_lower", text("lower(country)")),
        Index(
            "ix_golden_record_recent",
            text("updated_at DESC"),
            text("id DESC"),
        ),
        Index(
            "ix_golden_record_name_lower",
            text("lower(customer_name)"),
            text("id"),
        ),
        Index(
            "ix_golden_record_version",
            text("version DESC"),
            text("id DESC"),
        ),
        {"schema": "mdm_golden"},
    )

    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True,
    )
    golden_key: Mapped[str] = mapped_column(String(320), nullable=False)

    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    gst_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    customer_type: Mapped[str] = mapped_column(String(20), nullable=False)

    source_ingestion_ids: Mapped[list[int]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    field_sources: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("1"),
    )
    promoted_by: Mapped[str | None] = mapped_column(String(100), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
