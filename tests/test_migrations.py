"""Alembic migration tests.

These run fully offline: the revision graph is read from the script
directory and upgrade/downgrade SQL is rendered with ``--sql`` mode,
so no database connection is needed.
"""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def alembic_config() -> Config:
    return Config(str(REPO_ROOT / "alembic.ini"))


def test_single_head_with_baseline_revision(alembic_config):
    script = ScriptDirectory.from_config(alembic_config)

    heads = script.get_heads()
    assert len(heads) == 1

    revisions = list(script.walk_revisions())
    baseline = revisions[-1]
    assert baseline.down_revision is None
    # Every revision except the baseline chains onto exactly one parent.
    for revision in revisions[:-1]:
        assert revision.down_revision is not None


def test_offline_upgrade_sql_creates_staging_schema(alembic_config, capsys):
    command.upgrade(alembic_config, "head", sql=True)
    sql = capsys.readouterr().out

    assert "CREATE SCHEMA IF NOT EXISTS mdm_staging" in sql
    assert "CREATE TABLE mdm_staging.customer_ingestion" in sql
    assert "GENERATED ALWAYS AS IDENTITY" in sql
    assert "raw_payload JSONB NOT NULL" in sql
    assert "uq_customer_source_record" in sql
    assert "chk_quality_status" in sql
    assert "chk_processing_status" in sql
    for index in (
        "ix_customer_ingestion_source_system",
        "ix_customer_ingestion_quality_status",
        "ix_customer_ingestion_processing_status",
    ):
        assert f"CREATE INDEX {index}" in sql


def test_offline_downgrade_sql_drops_staging_schema(alembic_config, capsys):
    command.downgrade(alembic_config, "0001:base", sql=True)
    sql = capsys.readouterr().out

    assert "DROP TABLE mdm_staging.customer_ingestion" in sql
    assert "DROP SCHEMA IF EXISTS mdm_staging" in sql
    for index in (
        "ix_customer_ingestion_source_system",
        "ix_customer_ingestion_quality_status",
        "ix_customer_ingestion_processing_status",
    ):
        assert f"DROP INDEX mdm_staging.{index}" in sql


def test_head_is_golden_filter_sort_index_revision(alembic_config):
    script = ScriptDirectory.from_config(alembic_config)
    assert script.get_heads() == ["0005"]
    revision = script.get_revision("0005")
    assert revision.down_revision == "0004"


def test_offline_upgrade_sql_adds_review_columns(alembic_config, capsys):
    command.upgrade(alembic_config, "0001:0002", sql=True)
    sql = capsys.readouterr().out

    assert "ALTER TABLE mdm_staging.customer_ingestion" in sql
    assert "ADD COLUMN reviewed_by VARCHAR(100)" in sql
    assert "ADD COLUMN review_note VARCHAR(1000)" in sql
    assert "ADD COLUMN reviewed_at TIMESTAMP WITH TIME ZONE" in sql


def test_offline_downgrade_sql_drops_review_columns(alembic_config, capsys):
    command.downgrade(alembic_config, "0002:0001", sql=True)
    sql = capsys.readouterr().out

    for column in ("reviewed_by", "review_note", "reviewed_at"):
        assert f"DROP COLUMN {column}" in sql


def test_offline_upgrade_sql_creates_golden_schema(alembic_config, capsys):
    command.upgrade(alembic_config, "0002:0003", sql=True)
    sql = capsys.readouterr().out

    assert "CREATE SCHEMA IF NOT EXISTS mdm_golden" in sql
    assert "CREATE TABLE mdm_golden.customer_golden_record" in sql
    assert "uq_golden_record_key" in sql
    assert "chk_golden_customer_type" in sql
    for index in ("ix_golden_record_email", "ix_golden_record_gst_number"):
        assert f"CREATE INDEX {index}" in sql


def test_offline_downgrade_sql_drops_golden_schema(alembic_config, capsys):
    command.downgrade(alembic_config, "0003:0002", sql=True)
    sql = capsys.readouterr().out

    assert "DROP TABLE mdm_golden.customer_golden_record" in sql
    assert "DROP SCHEMA IF EXISTS mdm_golden" in sql


TRIGRAM_INDEXES = (
    "ix_golden_record_name_trgm",
    "ix_golden_record_email_trgm",
    "ix_golden_record_phone_trgm",
    "ix_golden_record_city_trgm",
    "ix_golden_record_country_trgm",
    "ix_golden_record_gst_number_trgm",
    "ix_golden_record_golden_key_trgm",
)

FILTER_SORT_INDEXES = (
    "ix_golden_record_city_lower",
    "ix_golden_record_country_lower",
    "ix_golden_record_recent",
    "ix_golden_record_name_lower",
    "ix_golden_record_version",
)


def test_offline_upgrade_sql_adds_trigram_search_indexes(alembic_config, capsys):
    command.upgrade(alembic_config, "0003:0004", sql=True)
    sql = capsys.readouterr().out

    assert "CREATE EXTENSION IF NOT EXISTS pg_trgm" in sql
    for index in TRIGRAM_INDEXES:
        assert f"CREATE INDEX {index} ON mdm_golden.customer_golden_record" in sql
    assert sql.count("USING gin") == len(TRIGRAM_INDEXES)
    assert sql.count("gin_trgm_ops") == len(TRIGRAM_INDEXES)


def test_offline_downgrade_sql_drops_trigram_indexes_keeps_extension(
    alembic_config, capsys
):
    command.downgrade(alembic_config, "0004:0003", sql=True)
    sql = capsys.readouterr().out

    for index in TRIGRAM_INDEXES:
        assert f"DROP INDEX mdm_golden.{index}" in sql
    # The extension is database-wide and may be in use elsewhere
    # by now, so the downgrade must not drop it.
    assert "DROP EXTENSION" not in sql


def test_offline_upgrade_sql_adds_filter_sort_indexes(alembic_config, capsys):
    command.upgrade(alembic_config, "0004:0005", sql=True)
    sql = capsys.readouterr().out

    for index in FILTER_SORT_INDEXES:
        assert f"CREATE INDEX {index} ON mdm_golden.customer_golden_record" in sql
    # Expression indexes must match the lower(...) the repository
    # queries, and sort indexes the ORDER BY direction.
    assert "(lower(city))" in sql
    assert "(lower(country))" in sql
    assert "(updated_at DESC, id DESC)" in sql
    assert "(lower(customer_name), id)" in sql
    assert "(version DESC, id DESC)" in sql


def test_offline_downgrade_sql_drops_filter_sort_indexes(alembic_config, capsys):
    command.downgrade(alembic_config, "0005:0004", sql=True)
    sql = capsys.readouterr().out

    for index in FILTER_SORT_INDEXES:
        assert f"DROP INDEX mdm_golden.{index}" in sql
