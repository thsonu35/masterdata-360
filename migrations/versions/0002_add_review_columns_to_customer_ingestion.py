"""Add steward review columns to customer_ingestion.

The approval workflow records who decided, when, and why:
``reviewed_by`` / ``reviewed_at`` / ``review_note``. All three are
nullable because a record has no reviewer until a steward acts on it,
and existing rows predate the workflow.

Note for docker-compose databases: db/init.sql still creates the
baseline (0001) table, so stamp ``0001`` -- not ``head`` -- and then
``alembic upgrade head`` to apply this revision (docs/migrations.md).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-22
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "customer_ingestion",
        sa.Column("reviewed_by", sa.String(length=100), nullable=True),
        schema="mdm_staging",
    )
    op.add_column(
        "customer_ingestion",
        sa.Column("review_note", sa.String(length=1000), nullable=True),
        schema="mdm_staging",
    )
    op.add_column(
        "customer_ingestion",
        sa.Column(
            "reviewed_at", sa.DateTime(timezone=True), nullable=True
        ),
        schema="mdm_staging",
    )


def downgrade() -> None:
    op.drop_column(
        "customer_ingestion", "reviewed_at", schema="mdm_staging"
    )
    op.drop_column(
        "customer_ingestion", "review_note", schema="mdm_staging"
    )
    op.drop_column(
        "customer_ingestion", "reviewed_by", schema="mdm_staging"
    )
