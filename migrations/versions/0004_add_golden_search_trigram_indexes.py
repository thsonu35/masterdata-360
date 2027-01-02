"""Add trigram indexes for golden-record free-text search.

The list/export ``search`` parameter is a case-insensitive
substring match (``ILIKE '%term%'``) across the customer's name,
email, phone, city, country, GSTIN and golden key (see
``SEARCH_COLUMNS`` in ``app/repositories/golden.py``). A leading
wildcard cannot use an ordinary B-tree index, so without help
every search is a sequential scan. The ``pg_trgm`` extension's
GIN indexes (``gin_trgm_ops``) support exactly this pattern:
PostgreSQL extracts trigrams from the search term and uses them
to find candidate rows, then rechecks the ``ILIKE`` itself.

One index per searched column, because the query ORs the columns
together and PostgreSQL can only bitmap-OR indexes that each
cover one side of that OR.

The extension is created here rather than assumed present. Note
``CREATE EXTENSION`` needs a privileged role on some managed
PostgreSQL services; if it fails there, an admin can create
``pg_trgm`` once by hand and this revision then runs unchanged
(``IF NOT EXISTS``). The downgrade deliberately leaves the
extension installed: it is database-wide and other objects may
have started using it since.

Revision ID: 0004
Revises: 0003
Create Date: 2027-01-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (index name, column) for every column the free-text search
# matches against. Keep in step with SEARCH_COLUMNS in
# app/repositories/golden.py; tests/test_golden_search_indexes.py
# fails if a searched column has no trigram index.
TRIGRAM_INDEXES = (
    ("ix_golden_record_name_trgm", "customer_name"),
    ("ix_golden_record_email_trgm", "email"),
    ("ix_golden_record_phone_trgm", "phone"),
    ("ix_golden_record_city_trgm", "city"),
    ("ix_golden_record_country_trgm", "country"),
    ("ix_golden_record_gst_number_trgm", "gst_number"),
    ("ix_golden_record_golden_key_trgm", "golden_key"),
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for index_name, column in TRIGRAM_INDEXES:
        op.create_index(
            index_name,
            "customer_golden_record",
            [column],
            schema="mdm_golden",
            postgresql_using="gin",
            postgresql_ops={column: "gin_trgm_ops"},
        )


def downgrade() -> None:
    for index_name, _column in reversed(TRIGRAM_INDEXES):
        op.drop_index(
            index_name,
            table_name="customer_golden_record",
            schema="mdm_golden",
        )
    # pg_trgm itself is left installed on purpose (see module
    # docstring): dropping a shared extension could break objects
    # created after this revision.
