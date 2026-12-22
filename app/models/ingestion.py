from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Identity,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class CustomerIngestion(Base):
    __tablename__ = "customer_ingestion"
    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_record_id",
            name="uq_customer_source_record",
        ),
        CheckConstraint(
            "quality_status IN ('pending', 'passed', 'warning', 'failed')",
            name="chk_quality_status",
        ),
        CheckConstraint(
            """
            processing_status IN (
                'received', 'validated', 'duplicate_review',
                'pending_approval', 'approved', 'rejected', 'failed'
            )
            """,
            name="chk_processing_status",
        ),
        # Support the filtered list endpoint (source / quality /
        # processing). Declared here, not just in db/init.sql, so
        # Alembic autogenerate sees the same indexes the database has.
        Index("ix_customer_ingestion_source_system", "source_system"),
        Index("ix_customer_ingestion_quality_status", "quality_status"),
        Index(
            "ix_customer_ingestion_processing_status", "processing_status"
        ),
        {"schema": "mdm_staging"},
    )

    id: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=True),
        primary_key=True,
    )

    source_system: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    source_record_id: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )

    quality_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'pending'"),
    )

    processing_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'received'"),
    )

    validation_warnings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Steward review audit trail (migration 0002): who took the last
    # approval action, when, and the note/reason they gave. Null
    # until a steward submits, approves or rejects the record.
    reviewed_by: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    review_note: Mapped[str | None] = mapped_column(
        String(1000), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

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