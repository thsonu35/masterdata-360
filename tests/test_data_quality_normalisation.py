import pytest

from app.services.data_quality import normalize_city, normalize_customer_name


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("SOHAN SINGH THAKUR", "Sohan Singh Thakur"),
        ("sohan singh", "Sohan Singh"),
        ("  Acme   Traders  ", "Acme Traders"),
        ("ABC Traders", "ABC Traders"),  # short all-caps = acronym
        ("IBM India", "IBM India"),
        ("McDonald", "McDonald"),  # deliberate casing preserved
        ("MARY-ANN D'SOUZA", "Mary-Ann D'souza"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_normalize_customer_name(raw, expected):
    assert normalize_customer_name(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Bangalore", "Bengaluru"),
        ("BANGALORE", "Bengaluru"),
        (" bombay ", "Mumbai"),
        ("Gurgaon", "Gurugram"),
        ("vizag", "Visakhapatnam"),
        ("new delhi", "New Delhi"),
        ("PUNE", "Pune"),
        ("Bengaluru", "Bengaluru"),  # already canonical
        ("", None),
        (None, None),
    ],
)
def test_normalize_city(raw, expected):
    assert normalize_city(raw) == expected
