"""Add B-tree indexes for golden-record filters and sort orders.

Migration 0004 covered the free-text search; the rest of the
list/export query shape still had no index support:

- ``city``/``country`` filters compare ``lower(column)`` for
  case-insensitive exact matching, which a plain column index
  cannot serve -- these are expression indexes on the same
  ``lower(...)`` the repository queries.
- The three sort orders (``SORT_ORDERS`` in
  ``app/repositories/golden.py``) each end in an ``id``
  tie-breaker for stable pagination, so the indexes carry the
  same column order and direction: ``recent``
  (``updated_at DESC, id DESC``), ``name``
  (``lower(customer_name), id``) and ``version``
  (``version DESC, id DESC``). With a matching index the first
  page is read in order instead of sorting the whole filtered
  set.

Deliberately no index on ``customer_type``: it has two values,
so the planner would rarely choose an index for it, and it
would still cost write time on every promotion. It combines
fine with the indexes above via bitmap AND when other filters
narrow the set.

Revision ID: 0005
Revises: 0004
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (index name, indexed expressions in order)
FILTER_SORT_INDEXES = (
    ("ix_golden_record_city_lower", ("lower(city)",)),
    ("ix_golden_record_country_lower", ("lower(country)",)),
    ("ix_golden_record_recent", ("updated_at DESC", "id DESC")),
    ("ix_golden_record_name_lower", ("lower(customer_name)", "id")),
    ("ix_golden_record_version", ("version DESC", "id DESC")),
)


def upgrade() -> None:
    for index_name, expressions in FILTER_SORT_INDEXES:
        op.create_index(
            index_name,
            "customer_golden_record",
            [sa.text(expression) for expression in expressions],
            schema="mdm_golden",
        )


def downgrade() -> None:
    for index_name, _expressions in reversed(FILTER_SORT_INDEXES):
        op.drop_index(
            index_name,
            table_name="customer_golden_record",
            schema="mdm_golden",
        )
