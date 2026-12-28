import pytest

from app.services.data_quality import is_disposable_email


@pytest.mark.parametrize(
    "email",
    [
        "someone@mailinator.com",
        "someone@MAILINATOR.COM",
        "someone@inbox.mailinator.com",  # subdomain of a provider
        "temp@10minutemail.com",
        "temp@yopmail.com",
        "temp@guerrillamail.com",
    ],
)
def test_disposable_domains_detected(email):
    assert is_disposable_email(email) is True


@pytest.mark.parametrize(
    "email",
    [
        "accounts@acme.example",
        "sohan@gmail.com",
        "someone@notmailinator.com",  # suffix lookalike, not a subdomain
        "someone@mailinator.com.evil.example",
        "",
        None,
        "not-an-email",
        "someone@",
    ],
)
def test_regular_and_malformed_emails_pass(email):
    assert is_disposable_email(email) is False
