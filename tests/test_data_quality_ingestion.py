"""Data-quality rules as seen through the ingestion boundary."""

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
        source_record_id="CUST-2001",
        customer=customer,
    )


def test_name_and_city_normalised_in_payload():
    request = make_request(
        customer_name="  SOHAN   SINGH ", city="bangalore"
    )

    assert request.customer.customer_name == "Sohan Singh"
    assert request.customer.city == "Bengaluru"
    # The stored raw payload carries the canonical spelling too.
    payload = request.model_dump(mode="json")
    assert payload["customer"]["city"] == "Bengaluru"


def test_disposable_email_warns_but_still_valid():
    result = validate_customer_data(
        make_request(email="temp@mailinator.com")
    )

    assert result["quality_status"] == "warning"
    assert any(
        warning["field"] == "email"
        and "disposable" in warning["message"]
        for warning in result["warnings"]
    )


def test_regular_email_has_no_disposable_warning():
    result = validate_customer_data(make_request())

    assert result["quality_status"] == "passed"
    assert result["warnings"] == []
