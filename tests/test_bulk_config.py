"""Bulk-ingestion batch-size configuration."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE = {
    "DATABASE_HOST": "localhost",
    "DATABASE_NAME": "masterdata_test",
    "DATABASE_USER": "test",
    "DATABASE_PASSWORD": "test",
}


def test_bulk_max_records_defaults_to_100():
    assert Settings(**BASE).BULK_INGESTION_MAX_RECORDS == 100


@pytest.mark.parametrize("value", [1, 250, 1000])
def test_bulk_max_records_accepts_sane_values(value):
    settings = Settings(**BASE, BULK_INGESTION_MAX_RECORDS=value)
    assert settings.BULK_INGESTION_MAX_RECORDS == value


@pytest.mark.parametrize("value", [0, -5, 1001])
def test_bulk_max_records_rejects_out_of_range(value):
    with pytest.raises(ValidationError):
        Settings(**BASE, BULK_INGESTION_MAX_RECORDS=value)
