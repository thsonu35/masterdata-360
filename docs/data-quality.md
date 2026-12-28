# Data-quality rules

Ingestion never rejects a record for quality problems alone: issues
are reported as `warnings` with `quality_status: "warning"` so a
steward can review them in the approval workflow. Two kinds of rule
run today, both in `app/services/data_quality.py`.

## Normalisation (applied silently)

Display values are canonicalised at the schema boundary, so the
stored payload, duplicate checks and reporting all see one spelling:

- **Customer name** — repeated whitespace collapses and
  uniformly-cased words are title-cased (`SOHAN  SINGH` ->
  `Sohan Singh`). Deliberate casing is preserved (`McDonald`), and
  short all-caps words stay acronyms (`ABC Traders`, `IBM India`).
  Hyphenated parts are handled independently (`MARY-ANN` ->
  `Mary-Ann`).
- **City** — same casing rules, plus former/colloquial Indian city
  names resolve to the current official name: `Bangalore` ->
  `Bengaluru`, `Bombay` -> `Mumbai`, `Gurgaon` -> `Gurugram`,
  `Vizag` -> `Visakhapatnam`, and similar (see `CITY_ALIASES`).

Normalisation is intentionally conservative: it never guesses at
spellings it does not know, so an unknown city is only re-cased.

## Warnings (reported, not rejected)

Alongside the existing missing-field, phone-format and GSTIN checks,
validation now warns when the customer email uses a **disposable
email domain** (mailinator.com, yopmail.com, 10minutemail.com, ...;
subdomains of those providers count too). The record is still
accepted -- a disposable mailbox can be a deliberate privacy choice
-- but stewards are told it may not stay reachable:

```json
{
  "field": "email",
  "message": "Customer email uses a disposable email domain",
  "severity": "warning"
}
```

The provider list is a curated constant (`DISPOSABLE_EMAIL_DOMAINS`),
not a live lookup, so ingestion has no external dependency. Add new
providers there as they are observed in real traffic.
