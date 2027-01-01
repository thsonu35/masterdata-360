"""Bulk promotion batch size configuration."""

import pytest
from app.core.config import Settings
from pydantic import ValidationError

BASE = {
    "DATABASE_HOST": "localhost",
    "DATABASE_NAME": "masterdata_test",
    "DATABASE_USER": "test",
    "DATABASE_PASSWORD": "test",
}


def test_bulk_promotion_max_records_defaults_to_100():
    assert Settings(**BASE).BULK_PROMOTION_MAX_RECORDS == 100


@pytest.mark.parametrize("value", [1, 100, 1000])
def test_bulk_promotion_max_records_accepts_sane_values(value):
    settings = Settings(**BASE, BULK_PROMOTION_MAX_RECORDS=value)
    assert value == settings.BULK_PROMOTION_MAX_RECORDS


@pytest.mark.parametrize("value", [0, -5, 1001])
def test_bulk_promotion_max_records_rejects_out_of_range(value):
    with pytest.raises(ValidationError):
        Settings(**BASE, BULK_PROMOTION_MAX_RECORDS=value)
