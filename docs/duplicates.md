# Duplicate detection

The same real-world customer can arrive from several source systems
(CRM, ERP, a web form) under different source record IDs. The
idempotency constraint on `(source_system, source_record_id)` cannot
catch those, so MasterData 360 also compares the identity signals
inside each stored payload: **email**, **phone** and **GSTIN**.

## How matching works

Each field is normalised before comparison, so formatting differences
do not hide a match:

| Field | Normalisation | Example |
| --- | --- | --- |
| Email | trimmed, lower-cased | `Priya@Example.com` → `priya@example.com` |
| Phone | digits only; Indian `+91`/`91`/`0` prefix stripped | `+91 98765 43210` → `9876543210` |
| GSTIN | trimmed, upper-cased | `27aaapl1234c1z5` → `27AAAPL1234C1Z5` |

Email plus-tags and dots are deliberately **not** folded away, and
non-Indian phone numbers keep their country code — guessing wrong
would merge two different customers.

Matches are scored, and the score decides the classification:

| Match | Points |
| --- | --- |
| GSTIN | 50 |
| Email | 30 |
| Phone | 30 |

- **Probable** (50+): same GSTIN, or email and phone together.
- **Possible** (30–49): a single shared email or phone.

A field only counts when both records actually have it; two records
that are both missing an email are not duplicates of each other.

## Where it runs

1. **At ingestion** — after a new record is stored, it is checked
   against existing records. A probable duplicate moves the new
   record to `processing_status = duplicate_review` and the matches
   are returned in the ingestion response under `duplicates`.
   Possible matches are reported but do not change the status.
2. **On demand** — `GET /api/v1/ingestion/customers/{id}/duplicates`
   returns the scored candidates for any stored record, best first.

Nothing is merged, rejected or deleted automatically. Flagged records
wait in `duplicate_review` for the approval workflow; possible matches
are there for a human to glance at.

## Implementation notes

- Candidate lookup is a single PostgreSQL query over the JSONB
  payload (`raw_payload -> 'customer' ->> field`), comparing in
  normalised form; exact scoring then happens in Python so the rules
  live in one place (`app/services/duplicates.py`).
- Records with no email, phone or GSTIN skip the check entirely.
- The candidate scan is capped at 50 rows, newest first.
