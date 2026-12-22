"""Parity between the migrations, the SQLAlchemy model and db/init.sql.

db/init.sql creates the baseline (0001) table; later revisions add
columns on top, and the ORM metadata describes the final shape. If
they drift apart, autogenerate produces phantom migrations and fresh
installs differ from migrated ones, so this test pins baseline +
later revisions == model, and init.sql == baseline.
"""

import importlib.util
from pathlib import Path

from sqlalchemy import CheckConstraint, UniqueConstraint

from app.database.base import Base
import app.models.ingestion  # noqa: F401  (registers the table)

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE = (
    REPO_ROOT
    / "migrations"
    / "versions"
    / "0001_create_mdm_staging_customer_ingestion.py"
)
REVIEW_COLUMNS_REVISION = (
    REPO_ROOT
    / "migrations"
    / "versions"
    / "0002_add_review_columns_to_customer_ingestion.py"
)
# Columns added after the baseline; db/init.sql does not create them.
POST_BASELINE_COLUMNS = {"reviewed_by", "review_note", "reviewed_at"}


class _RecordingOp:
    """Stand-in for alembic.op that records what upgrade() would do."""

    def __init__(self):
        self.executed = []
        self.tables = {}
        self.indexes = {}
        self.added_columns = {}
        self.dropped_columns = []

    def execute(self, statement):
        self.executed.append(str(statement))

    def create_table(self, name, *columns_and_constraints, schema=None):
        self.tables[(schema, name)] = columns_and_constraints

    def create_index(self, name, table_name, columns, schema=None):
        self.indexes[name] = (schema, table_name, list(columns))

    def add_column(self, table_name, column, schema=None):
        self.added_columns[column.name] = (schema, table_name, column)

    def drop_column(self, table_name, column_name, schema=None):
        self.dropped_columns.append((schema, table_name, column_name))


def _load_revision(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_baseline_upgrade() -> _RecordingOp:
    module = _load_revision(BASELINE)
    recorder = _RecordingOp()
    module.op = recorder
    module.upgrade()
    return recorder


def test_baseline_migration_matches_model_metadata():
    recorder = _run_baseline_upgrade()
    table = Base.metadata.tables["mdm_staging.customer_ingestion"]

    assert any(
        "CREATE SCHEMA" in stmt and "mdm_staging" in stmt
        for stmt in recorder.executed
    )

    items = recorder.tables[("mdm_staging", "customer_ingestion")]
    migration_columns = {
        item.name: item for item in items if hasattr(item, "nullable")
    }
    assert set(migration_columns) == (
        set(table.columns.keys()) - POST_BASELINE_COLUMNS
    )
    for name in migration_columns:
        column = table.columns[name]
        migrated = migration_columns[name]
        assert migrated.nullable == column.nullable, name
        assert type(migrated.type) is type(column.type), name
        if isinstance(column.type, type(migrated.type)) and hasattr(
            column.type, "length"
        ):
            assert migrated.type.length == column.type.length, name

    migration_constraints = {
        item.name
        for item in items
        if isinstance(item, (CheckConstraint, UniqueConstraint))
    }
    model_constraints = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, (CheckConstraint, UniqueConstraint))
    }
    assert migration_constraints == model_constraints

    assert set(recorder.indexes) == {index.name for index in table.indexes}
    for index in table.indexes:
        schema, table_name, columns = recorder.indexes[index.name]
        assert schema == "mdm_staging"
        assert table_name == "customer_ingestion"
        assert columns == [column.name for column in index.columns]


def test_init_sql_declares_same_table_and_indexes():
    init_sql = (REPO_ROOT / "db" / "init.sql").read_text()
    table = Base.metadata.tables["mdm_staging.customer_ingestion"]

    assert "CREATE TABLE IF NOT EXISTS mdm_staging.customer_ingestion" in (
        init_sql
    )
    for column in table.columns:
        if column.name not in POST_BASELINE_COLUMNS:
            assert column.name in init_sql
    for index in table.indexes:
        assert index.name in init_sql
    for constraint in table.constraints:
        if isinstance(constraint, (CheckConstraint, UniqueConstraint)):
            assert constraint.name in init_sql


def test_review_columns_revision_matches_model_metadata():
    module = _load_revision(REVIEW_COLUMNS_REVISION)
    assert module.down_revision == "0001"
    recorder = _RecordingOp()
    module.op = recorder
    module.upgrade()

    table = Base.metadata.tables["mdm_staging.customer_ingestion"]
    assert set(recorder.added_columns) == POST_BASELINE_COLUMNS
    for name, (schema, table_name, migrated) in (
        recorder.added_columns.items()
    ):
        assert (schema, table_name) == ("mdm_staging", "customer_ingestion")
        column = table.columns[name]
        assert migrated.nullable == column.nullable, name
        assert type(migrated.type) is type(column.type), name
        if hasattr(column.type, "length"):
            assert migrated.type.length == column.type.length, name

    module.downgrade()
    assert {name for _, _, name in recorder.dropped_columns} == (
        POST_BASELINE_COLUMNS
    )
