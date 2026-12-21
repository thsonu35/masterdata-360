"""Match-key normalisation and scoring for duplicate detection."""

from app.services.duplicates import (
    classify,
    extract_match_keys,
    normalize_email,
    normalize_gstin,
    normalize_phone,
    score_match,
)


def test_email_normalisation_lowercases_and_trims():
    assert normalize_email("  Priya.Sharma@Example.COM ") == "priya.sharma@example.com"
    assert normalize_email(None) is None
    assert normalize_email("   ") is None


def test_indian_phone_formats_normalise_to_ten_digits():
    expected = "9876543210"
    assert normalize_phone("9876543210") == expected
    assert normalize_phone("+91 98765 43210") == expected
    assert normalize_phone("91-98765-43210") == expected
    assert normalize_phone("09876543210") == expected
    assert normalize_phone("(0) 98765 43210") == expected


def test_international_phone_keeps_country_code():
    assert normalize_phone("+1 (415) 555-0132") == "14155550132"
    # A US number ending in the same digits as an Indian mobile must
    # not collide with it.
    assert normalize_phone("+1 98765 43210") != normalize_phone("9876543210")


def test_phone_without_digits_is_none():
    assert normalize_phone(None) is None
    assert normalize_phone("not a phone") is None


def test_gstin_normalisation_uppercases():
    assert normalize_gstin(" 27aaapl1234c1z5 ") == "27AAAPL1234C1Z5"
    assert normalize_gstin(None) is None
    assert normalize_gstin("") is None


def test_extract_match_keys_from_stored_payload():
    payload = {
        "source_system": "crm",
        "customer": {
            "customer_name": "Priya Sharma",
            "email": "Priya@Example.com",
            "phone": "+91 98765 43210",
            "gst_number": "27aaapl1234c1z5",
        },
    }
    assert extract_match_keys(payload) == {
        "email": "priya@example.com",
        "phone": "9876543210",
        "gst_number": "27AAAPL1234C1Z5",
    }


def test_extract_match_keys_tolerates_malformed_payloads():
    empty = {"email": None, "phone": None, "gst_number": None}
    assert extract_match_keys(None) == empty
    assert extract_match_keys({}) == empty
    assert extract_match_keys({"customer": "oops"}) == empty


def keys(email=None, phone=None, gst_number=None):
    return {"email": email, "phone": phone, "gst_number": gst_number}


def test_gstin_match_alone_is_probable():
    score, matched = score_match(
        keys(gst_number="27AAAPL1234C1Z5"), keys(gst_number="27AAAPL1234C1Z5")
    )
    assert (score, matched) == (50, ["gst_number"])
    assert classify(score) == "probable"


def test_email_and_phone_together_are_probable():
    a = keys(email="a@example.com", phone="9876543210")
    score, matched = score_match(a, dict(a))
    assert score == 60
    assert sorted(matched) == ["email", "phone"]
    assert classify(score) == "probable"


def test_single_contact_match_is_only_possible():
    score, _ = score_match(
        keys(email="a@example.com"), keys(email="a@example.com")
    )
    assert classify(score) == "possible"


def test_missing_fields_never_match_each_other():
    score, matched = score_match(keys(), keys())
    assert (score, matched) == (0, [])
    assert classify(score) is None


def test_different_customers_do_not_match():
    a = keys(email="a@example.com", phone="9876543210")
    b = keys(email="b@example.com", phone="9812345678")
    assert score_match(a, b) == (0, [])
