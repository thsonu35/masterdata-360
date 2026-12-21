"""Duplicate detection across ingested customer records.

The same real-world customer can arrive from several source systems
(CRM, ERP, a web form) under different source record IDs, so the
idempotency constraint on ``(source_system, source_record_id)`` does
not catch them. This module compares the identity signals inside the
stored payload -- email, phone and GSTIN -- after normalising away
formatting differences, and scores how strongly two records look like
the same customer.

Scoring is deliberately simple and explainable:

- GSTIN match ......... 50 points (a GSTIN identifies one business)
- email match ......... 30 points
- phone match ......... 30 points

A score of 50+ is a *probable* duplicate (same GSTIN, or email and
phone together); 30-49 is a *possible* duplicate worth a human look.
Nothing is merged or rejected automatically -- probable duplicates are
flagged ``duplicate_review`` for the approval workflow.
"""

import re
from typing import Any

# Field weights; see module docstring for the reasoning.
MATCH_WEIGHTS = {"gst_number": 50, "email": 30, "phone": 30}

PROBABLE_THRESHOLD = 50
POSSIBLE_THRESHOLD = 30

_NON_DIGITS = re.compile(r"\D")


def normalize_email(email: str | None) -> str | None:
    """Lower-case and trim an email for comparison.

    Plus-tags and dots are left alone: ``a+b@x.com`` and ``a@x.com``
    may be different mailboxes outside Gmail, and guessing wrong
    merges two different customers.
    """
    if not email:
        return None
    normalized = email.strip().lower()
    return normalized or None


def normalize_phone(phone: str | None) -> str | None:
    """Reduce a phone number to its comparable digit form.

    Indian numbers written as ``+91 98765 43210``, ``09876543210`` or
    ``9876543210`` all normalise to the 10-digit mobile. Other
    international numbers keep their full digit string (country code
    included), so ``+1 415 ...`` never collides with an Indian mobile
    that happens to share the last digits.
    """
    if not phone:
        return None
    digits = _NON_DIGITS.sub("", phone)
    if not digits:
        return None
    # Indian mobile with country/trunk prefix: 91 + 10 digits, or
    # 0 + 10 digits, where the mobile itself starts with 6-9.
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return digits[1:]
    return digits


def normalize_gstin(gst_number: str | None) -> str | None:
    """Upper-case and trim a GSTIN; it is case-insensitive by spec."""
    if not gst_number:
        return None
    normalized = gst_number.strip().upper()
    return normalized or None


def extract_match_keys(payload: dict[str, Any] | None) -> dict[str, str | None]:
    """Pull the normalised identity keys out of a stored raw payload.

    Payloads are the original ingestion request, so the customer
    fields live under ``payload["customer"]``. Missing or malformed
    payloads yield all-``None`` keys instead of raising, because old
    or partial records should simply never match.
    """
    customer = {}
    if isinstance(payload, dict):
        raw_customer = payload.get("customer")
        if isinstance(raw_customer, dict):
            customer = raw_customer
    return {
        "email": normalize_email(customer.get("email")),
        "phone": normalize_phone(customer.get("phone")),
        "gst_number": normalize_gstin(customer.get("gst_number")),
    }


def score_match(
    keys_a: dict[str, str | None], keys_b: dict[str, str | None]
) -> tuple[int, list[str]]:
    """Score two sets of match keys; return (score, matched fields).

    A field only counts when both sides have a value and they are
    equal -- two records that are both missing an email are not
    thereby duplicates of each other.
    """
    matched = [
        field
        for field in MATCH_WEIGHTS
        if keys_a.get(field) and keys_a[field] == keys_b.get(field)
    ]
    return sum(MATCH_WEIGHTS[field] for field in matched), matched


def classify(score: int) -> str | None:
    """Bucket a match score: 'probable', 'possible', or None."""
    if score >= PROBABLE_THRESHOLD:
        return "probable"
    if score >= POSSIBLE_THRESHOLD:
        return "possible"
    return None


def find_duplicates(db, record) -> list[dict]:
    """Score every candidate duplicate of ``record``, best first.

    ``record`` is a stored ingestion (anything with ``id`` and
    ``raw_payload``). Returns one dict per candidate that reaches at
    least the *possible* threshold, with the score, classification
    and the fields that matched, so callers can explain the flag.
    """
    # Imported here to keep the pure normalisation helpers above
    # importable without the database layer.
    from app.repositories.ingestion import find_duplicate_candidates

    keys = extract_match_keys(record.raw_payload)
    if not any(keys.values()):
        return []

    results = []
    for candidate in find_duplicate_candidates(
        db, keys, exclude_id=record.id
    ):
        score, matched = score_match(
            keys, extract_match_keys(candidate.raw_payload)
        )
        classification = classify(score)
        if classification is None:
            continue
        results.append(
            {
                "ingestion_id": candidate.id,
                "source_system": candidate.source_system,
                "source_record_id": candidate.source_record_id,
                "score": score,
                "classification": classification,
                "matched_fields": matched,
            }
        )
    results.sort(key=lambda item: (-item["score"], item["ingestion_id"]))
    return results
