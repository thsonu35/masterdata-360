"""Unit tests for API-key parsing, authentication and config rules."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import authenticate, parse_api_keys

CRM_KEY = "crm-test-key-0123456789abcdef"
ERP_KEY = "erp-test-key-fedcba9876543210"
RAW = f"crm:{CRM_KEY},erp:{ERP_KEY}"

DB = {
    "DATABASE_HOST": "localhost",
    "DATABASE_NAME": "masterdata_test",
    "DATABASE_USER": "test",
    "DATABASE_PASSWORD": "test",
}


def test_parse_multiple_source_systems():
    assert parse_api_keys(RAW) == {"crm": CRM_KEY, "erp": ERP_KEY}


def test_parse_tolerates_whitespace_and_empty_entries():
    assert parse_api_keys(f" crm : {CRM_KEY} , ,") == {"crm": CRM_KEY}
    assert parse_api_keys("") == {}
    assert parse_api_keys("   ") == {}


def test_parse_rejects_malformed_entries_without_leaking_keys():
    for raw in ("crm", "crm:", f":{CRM_KEY}", "crm:short"):
        with pytest.raises(ValueError) as excinfo:
            parse_api_keys(raw)
        assert CRM_KEY not in str(excinfo.value)


def test_parse_rejects_duplicate_source_system():
    with pytest.raises(ValueError, match="duplicate"):
        parse_api_keys(f"crm:{CRM_KEY},crm:{ERP_KEY}")


def test_authenticate_returns_owning_source_system():
    assert authenticate(CRM_KEY, RAW) == "crm"
    assert authenticate(ERP_KEY, RAW) == "erp"


def test_authenticate_rejects_unknown_missing_and_empty_keys():
    assert authenticate("not-a-real-key-0123456789", RAW) is None
    assert authenticate(None, RAW) is None
    assert authenticate("", RAW) is None
    # A prefix of a real key is still wrong.
    assert authenticate(CRM_KEY[:-1], RAW) is None


def test_production_refuses_to_start_without_api_keys():
    with pytest.raises(ValidationError, match="API_KEYS"):
        Settings(APP_ENV="production", API_KEYS="", **DB)


def test_production_accepts_configured_api_keys():
    settings = Settings(APP_ENV="production", API_KEYS=RAW, **DB)
    assert settings.API_KEYS == RAW


def test_development_may_run_without_api_keys():
    settings = Settings(APP_ENV="development", API_KEYS="", **DB)
    assert settings.API_KEYS == ""
