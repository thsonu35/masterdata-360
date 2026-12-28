import re

from app.schemas.ingestion import CustomerIngestionRequest
from app.services.data_quality import is_disposable_email

# Indian GSTIN: 2-digit state code, 10-character PAN, entity code,
# the letter "Z", and a checksum character.
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

# Indian mobile numbers, optionally prefixed with +91 / 91 / 0.
INDIAN_MOBILE_PATTERN = re.compile(r"^(?:\+?91|0)?[6-9]\d{9}$")

# Generic international numbers in E.164-style format.
INTERNATIONAL_PHONE_PATTERN = re.compile(r"^\+\d{7,15}$")


def _is_valid_phone(phone: str) -> bool:
    compact = re.sub(r"[\s\-()]", "", phone)
    if compact.startswith("+91"):
        # Indian numbers must be valid mobiles, not just any
        # international-looking digit string.
        return bool(INDIAN_MOBILE_PATTERN.match(compact))
    return bool(INDIAN_MOBILE_PATTERN.match(compact) or INTERNATIONAL_PHONE_PATTERN.match(compact))


def _is_valid_gstin(gst_number: str) -> bool:
    return bool(GSTIN_PATTERN.match(gst_number.strip().upper()))


def validate_customer_data(
    request: CustomerIngestionRequest,
) -> dict:
    customer = request.customer

    warnings = []

    def add_warning(field: str, message: str) -> None:
        warnings.append(
            {
                "field": field,
                "message": message,
                "severity": "warning",
            }
        )

    # Optional contact information checks
    if not customer.email:
        add_warning("email", "Customer email is missing")
    elif is_disposable_email(str(customer.email)):
        # Warn, don't reject: the mailbox may be a deliberate privacy
        # choice, but stewards should know it may not stay reachable.
        add_warning(
            "email",
            "Customer email uses a disposable email domain",
        )

    if not customer.phone:
        add_warning("phone", "Customer phone number is missing")
    elif not _is_valid_phone(customer.phone):
        add_warning("phone", "Customer phone number format is invalid")

    if not customer.city:
        add_warning("city", "Customer city is missing")

    if not customer.country:
        add_warning("country", "Customer country is missing")

    # GST checks: expected for business customers, and must be a
    # well-formed GSTIN when supplied.
    if customer.customer_type == "business" and not customer.gst_number:
        add_warning(
            "gst_number",
            "GST number is missing for a business customer",
        )
    elif customer.gst_number and not _is_valid_gstin(customer.gst_number):
        add_warning("gst_number", "GST number format is invalid")

    return {
        "is_valid": True,
        "source_system": request.source_system,
        "source_record_id": request.source_record_id,
        "quality_status": "warning" if warnings else "passed",
        "warnings": warnings,
    }
