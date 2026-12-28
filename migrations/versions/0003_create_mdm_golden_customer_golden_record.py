"""Create the golden-record table in its own mdm_golden schema.

Approved staging records are promoted into
``mdm_golden.customer_golden_record`` -- one row per real-world
customer, keyed by the normalised identity (``golden_key``) it was
matched on. Keeping golden records in a separate schema from
``mdm_staging`` makes the trust boundary explicit: staging is raw
and disposable, golden is the version downstream systems read.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS mdm_golden")
    op.create_table(
        "customer_golden_record",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("golden_key", sa.String(length=320), nullable=False),
        sa.Column("customer_name", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("city", sa.String(length=100), nullable=True),
        sa.Column("country", sa.String(length=100), nullable=True),
        sa.Column("gst_number", sa.String(length=20), nullable=True),
        sa.Column("customer_type", sa.String(length=20), nullable=False),
        sa.Column(
            "source_ingestion_ids",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "field_sources",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "version",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("promoted_by", sa.String(length=100), nullable=True),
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
            "customer_type IN ('business', 'individual')",
            name="chk_golden_customer_type",
        ),
        sa.CheckConstraint("version >= 1", name="chk_golden_version_positive"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("golden_key", name="uq_golden_record_key"),
        schema="mdm_golden",
    )
    op.create_index(
        "ix_golden_record_email",
        "customer_golden_record",
        ["email"],
        schema="mdm_golden",
    )
    op.create_index(
        "ix_golden_record_gst_number",
        "customer_golden_record",
        ["gst_number"],
        schema="mdm_golden",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_golden_record_gst_number",
        table_name="customer_golden_record",
        schema="mdm_golden",
    )
    op.drop_index(
        "ix_golden_record_email",
        table_name="customer_golden_record",
        schema="mdm_golden",
    )
    op.drop_table("customer_golden_record", schema="mdm_golden")
    op.execute("DROP SCHEMA IF EXISTS mdm_golden")
