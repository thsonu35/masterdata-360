import pytest

from app.schemas.ingestion import CustomerIngestionRequest
from app.services.ingestion import validate_customer_data


def make_request(**customer_overrides) -> CustomerIngestionRequest:
    customer = {
        "customer_name": "Acme Traders",
        "email": "accounts@acme.example",
        "phone": "+91 98765 43210",
        "city": "Pune",
        "country": "India",
        "gst_number": "27ABCDE1234F1Z5",
        "customer_type": "business",
    }
    customer.update(customer_overrides)
    return CustomerIngestionRequest(
        source_system="crm",
        source_record_id="CUST-1001",
        customer=customer,
    )


def warning_fields(result: dict) -> set[str]:
    return {warning["field"] for warning in result["warnings"]}


def test_complete_business_customer_passes():
    result = validate_customer_data(make_request())

    assert result["quality_status"] == "passed"
    assert result["warnings"] == []
    assert result["source_system"] == "crm"
    assert result["source_record_id"] == "CUST-1001"


def test_missing_optional_fields_warn():
    result = validate_customer_data(
        make_request(email=None, phone=None, city=None, country=None)
    )

    assert result["quality_status"] == "warning"
    assert warning_fields(result) == {"email", "phone", "city", "country"}


@pytest.mark.parametrize(
    "phone",
    [
        "9876543210",
        "+919876543210",
        "+91 98765 43210",
        "098765-43210",
        "+1 415 555 0132",
    ],
)
def test_valid_phone_formats_pass(phone):
    result = validate_customer_data(make_request(phone=phone))

    assert "phone" not in warning_fields(result)


@pytest.mark.parametrize(
    "phone",
    [
        "12345",
        "abcdefghij",
        "1234567890",  # does not start with 6-9
        "+91 12345",
    ],
)
def test_invalid_phone_formats_warn(phone):
    result = validate_customer_data(make_request(phone=phone))

    assert result["quality_status"] == "warning"
    assert "phone" in warning_fields(result)


def test_business_customer_without_gst_warns():
    result = validate_customer_data(make_request(gst_number=None))

    assert "gst_number" in warning_fields(result)


def test_individual_customer_without_gst_passes():
    result = validate_customer_data(
        make_request(customer_type="individual", gst_number=None)
    )

    assert result["quality_status"] == "passed"


@pytest.mark.parametrize(
    "gst_number",
    ["27ABCDE1234F1Z5", "29abcde1234f1z5"],
)
def test_valid_gstin_passes(gst_number):
    result = validate_customer_data(make_request(gst_number=gst_number))

    assert "gst_number" not in warning_fields(result)


@pytest.mark.parametrize(
    "gst_number",
    ["27ABCDE1234F1Z", "GST123456789012", "27ABCDE12341FZ5"],
)
def test_invalid_gstin_warns(gst_number):
    result = validate_customer_data(make_request(gst_number=gst_number))

    assert result["quality_status"] == "warning"
    assert "gst_number" in warning_fields(result)
