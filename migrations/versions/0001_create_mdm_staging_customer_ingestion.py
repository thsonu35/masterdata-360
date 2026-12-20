"""Create mdm_staging schema and customer_ingestion table.

This is the baseline revision: it creates exactly what db/init.sql
creates on a fresh docker-compose volume, so a database built either
way ends up identical. Databases that already have the table from
init.sql should be stamped instead of upgraded (see
docs/migrations.md).

Revision ID: 0001
Revises:
Create Date: 2026-12-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS mdm_staging")

    op.create_table(
        "customer_ingestion",
        sa.Column(
            "id",
            sa.BigInteger(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("source_system", sa.String(length=100), nullable=False),
        sa.Column(
            "source_record_id", sa.String(length=100), nullable=False
        ),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "quality_status",
            sa.String(length=20),
            server_default=sa.text("'pending'"),
            nullable=False,
        ),
        sa.Column(
            "processing_status",
            sa.String(length=30),
            server_default=sa.text("'received'"),
            nullable=False,
        ),
        sa.Column(
            "validation_warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "processed_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quality_status IN ('pending', 'passed', 'warning', 'failed')",
            name="chk_quality_status",
        ),
        sa.CheckConstraint(
            """
            processing_status IN (
                'received', 'validated', 'duplicate_review',
                'pending_approval', 'approved', 'rejected', 'failed'
            )
            """,
            name="chk_processing_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_system",
            "source_record_id",
            name="uq_customer_source_record",
        ),
        schema="mdm_staging",
    )

    # Support the filtered list endpoint (source / quality / processing).
    op.create_index(
        "ix_customer_ingestion_source_system",
        "customer_ingestion",
        ["source_system"],
        schema="mdm_staging",
    )
    op.create_index(
        "ix_customer_ingestion_quality_status",
        "customer_ingestion",
        ["quality_status"],
        schema="mdm_staging",
    )
    op.create_index(
        "ix_customer_ingestion_processing_status",
        "customer_ingestion",
        ["processing_status"],
        schema="mdm_staging",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_customer_ingestion_processing_status",
        table_name="customer_ingestion",
        schema="mdm_staging",
    )
    op.drop_index(
        "ix_customer_ingestion_quality_status",
        table_name="customer_ingestion",
        schema="mdm_staging",
    )
    op.drop_index(
        "ix_customer_ingestion_source_system",
        table_name="customer_ingestion",
        schema="mdm_staging",
    )
    op.drop_table("customer_ingestion", schema="mdm_staging")
    # Only drops the schema when it is empty; if later objects were
    # added outside migrations this fails loudly instead of
    # destroying them.
    op.execute("DROP SCHEMA IF EXISTS mdm_staging")
