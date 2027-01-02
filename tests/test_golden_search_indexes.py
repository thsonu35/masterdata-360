"""Golden-record search columns must each have a trigram index.

The free-text search is ``ILIKE '%term%'`` ORed across
``SEARCH_COLUMNS``. That pattern can only use a ``gin_trgm_ops``
index per column (migration 0004); a column added to the search
without one silently turns every search back into a sequential
scan over that column's side of the OR. This test pins the two
together so the index is added in the same change as the column.
"""

from app.models.golden import CustomerGoldenRecord
from app.repositories.golden import SEARCH_COLUMNS


def _trigram_indexed_columns() -> set[str]:
    columns = set()
    for index in CustomerGoldenRecord.__table__.indexes:
        if index.dialect_options["postgresql"].get("using") != "gin":
            continue
        ops = index.dialect_options["postgresql"].get("ops") or {}
        for column in index.columns:
            if ops.get(column.name) == "gin_trgm_ops":
                columns.add(column.name)
    return columns


def test_every_search_column_has_a_trigram_index():
    searched = {column.name for column in SEARCH_COLUMNS}
    assert searched <= _trigram_indexed_columns()


def test_no_trigram_index_on_unsearched_columns():
    # The reverse direction matters too: a trigram index costs
    # write time on every promotion, so one left behind after a
    # column leaves the search should be dropped, not kept.
    searched = {column.name for column in SEARCH_COLUMNS}
    assert _trigram_indexed_columns() <= searched
