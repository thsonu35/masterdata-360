"""Golden-record export size configuration."""

import pytest
from app.core.config import Settings
from pydantic import ValidationError

BASE = {
    "DATABASE_HOST": "localhost",
    "DATABASE_NAME": "masterdata_test",
    "DATABASE_USER": "test",
    "DATABASE_PASSWORD": "test",
}


def test_export_max_records_defaults_to_1000():
    assert Settings(**BASE).GOLDEN_EXPORT_MAX_RECORDS == 1000


@pytest.mark.parametrize("value", [1, 500, 10000])
def test_export_max_records_accepts_sane_values(value):
    settings = Settings(**BASE, GOLDEN_EXPORT_MAX_RECORDS=value)
    assert value == settings.GOLDEN_EXPORT_MAX_RECORDS


@pytest.mark.parametrize("value", [0, -5, 10001])
def test_export_max_records_rejects_out_of_range(value):
    with pytest.raises(ValidationError):
        Settings(**BASE, GOLDEN_EXPORT_MAX_RECORDS=value)
