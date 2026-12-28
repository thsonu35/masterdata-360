"""Golden-key, survivorship merge and promotion-guard tests.

These rules are pure logic (app/services/golden.py), so they are
tested directly: identity priority and normalisation, the
most-recent-approved-wins merge with its empty-never-overwrites
guard, field provenance, and the approved-only promotion gate.
"""

import pytest
from app.services.golden import (
    GOLDEN_FIELDS,
    PromotionNotAllowedError,
    ensure_promotable,
    golden_key_for,
    merge_customer,
)

FULL_CUSTOMER = {
    "customer_name": "Acme Traders",
    "email": "ops@acme.example",
    "phone": "9876543210",
    "city": "Pune",
    "country": "India",
    "gst_number": "27AAPFU0939F1ZV",
    "customer_type": "business",
}


# --- golden key -----------------------------------------------------


def test_golden_fields_cover_the_customer_payload():
    assert GOLDEN_FIELDS == (
        "customer_name",
        "email",
        "phone",
        "city",
        "country",
        "gst_number",
        "customer_type",
    )


def test_gstin_wins_over_email_and_phone():
    key = golden_key_for(FULL_CUSTOMER, "crm", "C-1")
    assert key == "gst:27AAPFU0939F1ZV"


def test_gstin_is_normalised_before_keying():
    customer = {**FULL_CUSTOMER, "gst_number": " 27aapfu0939f1zv "}
    assert golden_key_for(customer, "crm", "C-1") == "gst:27AAPFU0939F1ZV"


def test_email_wins_over_phone_without_gstin():
    customer = {**FULL_CUSTOMER, "gst_number": None, "email": " Ops@Acme.Example "}
    assert golden_key_for(customer, "crm", "C-1") == "email:ops@acme.example"


def test_phone_is_used_without_gstin_or_email():
    customer = {**FULL_CUSTOMER, "gst_number": "", "email": None, "phone": "+91 98765 43210"}
    assert golden_key_for(customer, "crm", "C-1") == "phone:9876543210"


def test_blank_identity_fields_fall_through_to_source():
    customer = {"customer_name": "No Contact", "gst_number": "  ", "email": "", "phone": None}
    assert golden_key_for(customer, "erp", "E-42") == "source:erp:E-42"


def test_same_customer_keys_identically_across_formatting():
    a = golden_key_for({"email": "A@Example.com"}, "crm", "1")
    b = golden_key_for({"email": " a@example.COM "}, "erp", "2")
    assert a == b == "email:a@example.com"


# --- survivorship merge ----------------------------------------------


def test_first_promotion_takes_every_non_empty_field():
    result = merge_customer(None, FULL_CUSTOMER, ingestion_id=7)
    assert result["values"] == FULL_CUSTOMER
    assert result["field_sources"] == {field: 7 for field in GOLDEN_FIELDS}
    assert result["changed_fields"] == sorted(GOLDEN_FIELDS)


def test_first_promotion_leaves_missing_fields_empty_and_unsourced():
    result = merge_customer(None, {"customer_name": "Solo", "customer_type": "individual"}, 3)
    assert result["values"]["customer_name"] == "Solo"
    assert result["values"]["email"] is None
    assert "email" not in result["field_sources"]
    assert result["changed_fields"] == ["customer_name", "customer_type"]


def test_non_empty_incoming_value_wins():
    existing = {**FULL_CUSTOMER, "city": "Pune"}
    result = merge_customer(existing, {**FULL_CUSTOMER, "city": "Mumbai"}, 9, {"city": 4})
    assert result["values"]["city"] == "Mumbai"
    assert result["field_sources"]["city"] == 9
    assert result["changed_fields"] == ["city"]


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_empty_incoming_value_never_overwrites(empty):
    existing = {**FULL_CUSTOMER, "city": "Pune"}
    result = merge_customer(existing, {**FULL_CUSTOMER, "city": empty}, 9, {"city": 4})
    assert result["values"]["city"] == "Pune"
    assert result["field_sources"]["city"] == 4
    assert result["changed_fields"] == []


def test_identical_value_is_not_a_change_and_keeps_prior_source():
    result = merge_customer(FULL_CUSTOMER, dict(FULL_CUSTOMER), 9, {"email": 4, "city": 5})
    assert result["values"] == FULL_CUSTOMER
    assert result["field_sources"] == {"email": 4, "city": 5}
    assert result["changed_fields"] == []


def test_repromoting_same_record_is_a_no_op():
    first = merge_customer(None, FULL_CUSTOMER, ingestion_id=7)
    second = merge_customer(
        first["values"],
        FULL_CUSTOMER,
        ingestion_id=7,
        existing_field_sources=first["field_sources"],
    )
    assert second["values"] == first["values"]
    assert second["field_sources"] == first["field_sources"]
    assert second["changed_fields"] == []


def test_kept_fields_preserve_prior_sources():
    existing = {**FULL_CUSTOMER, "city": "Pune", "phone": "1111111111"}
    incoming = {**FULL_CUSTOMER, "city": "Mumbai", "phone": None}
    result = merge_customer(existing, incoming, 9, {"city": 4, "phone": 2})
    assert result["field_sources"]["city"] == 9
    assert result["field_sources"]["phone"] == 2
    assert result["values"]["phone"] == "1111111111"


def test_changed_fields_are_sorted():
    incoming = {**FULL_CUSTOMER, "phone": "9000000000", "city": "Mumbai", "country": "IN"}
    result = merge_customer(FULL_CUSTOMER, incoming, 9)
    assert result["changed_fields"] == ["city", "country", "phone"]


def test_unknown_incoming_fields_are_ignored():
    result = merge_customer(None, {**FULL_CUSTOMER, "loyalty_tier": "gold"}, 7)
    assert "loyalty_tier" not in result["values"]
    assert set(result["values"]) == set(GOLDEN_FIELDS)


def test_merge_does_not_mutate_its_inputs():
    existing = dict(FULL_CUSTOMER)
    incoming = {**FULL_CUSTOMER, "city": "Mumbai"}
    sources = {"city": 4}
    merge_customer(existing, incoming, 9, sources)
    assert existing["city"] == "Pune"
    assert incoming["city"] == "Mumbai"
    assert sources == {"city": 4}


# --- promotion guard --------------------------------------------------


def test_approved_record_is_promotable():
    assert ensure_promotable("approved") is None


@pytest.mark.parametrize(
    "status",
    ["received", "validated", "duplicate_review", "pending_approval", "rejected", "failed"],
)
def test_non_approved_record_is_not_promotable(status):
    with pytest.raises(PromotionNotAllowedError) as excinfo:
        ensure_promotable(status)
    assert status in str(excinfo.value)
    assert excinfo.value.current_status == status
    assert isinstance(excinfo.value, ValueError)
