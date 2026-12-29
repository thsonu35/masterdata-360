# Golden-record promotion

Approval says a staged record is trusted; promotion is what turns it
into the single version of the customer downstream systems read --
the **golden record**, stored in `mdm_golden.customer_golden_record`
(created by Alembic migration `0003`; run `alembic upgrade head` --
`db/init.sql` only creates the staging schema). The rules live in
`app/services/golden.py` (pure logic), orchestration in
`app/services/promotion.py`, persistence in
`app/repositories/golden.py`.

## Endpoints

```http
POST /api/v1/ingestion/customers/{ingestion_id}/promote
GET  /api/v1/ingestion/golden-records
GET  /api/v1/ingestion/golden-records/stats
GET  /api/v1/ingestion/golden-records/{golden_record_id}
```

Promotion takes the steward's name so every promotion is
attributable, mirroring `reviewed_by` on approval actions:

```json
{ "promoted_by": "sonu" }
```

and returns what happened:

```json
{
  "ingestion_id": 42,
  "golden_record_id": 7,
  "golden_key": "gst:27AAPFU0939F1ZV",
  "created": true,
  "changed_fields": ["city", "customer_name", "email"],
  "version": 1
}
```

`created` is `true` when this promotion created the golden record
and `false` when it merged into an existing one; `changed_fields`
names the fields this promotion actually changed. The `GET`
endpoint returns the full golden record, including lineage and
field sources (below).

## Reading golden records: list, search and stats

Downstream systems and stewards read the golden table through
three endpoints. All of them sit behind the same API-key guard as
the rest of the ingestion API (see [security.md](security.md)).

### List and search

```http
GET /api/v1/ingestion/golden-records?search=acme&customer_type=business&city=pune&sort=recent&limit=20&offset=0
```

Returns `{items, total, limit, offset}` -- the same page shape as
the ingestion list -- where each item is a full golden record
including lineage and field sources, and `total` counts the whole
filtered set.

- `search` (1-200 chars) is a case-insensitive substring match
  across customer name, email, phone, city, country, GSTIN and
  golden key: what a steward would type to find one customer.
  `%` and `_` in the term are matched literally, not as
  wildcards.
- `customer_type` (`business` | `individual`), `city` and
  `country` are exact-match filters; city/country compare
  case-insensitively, so `pune` finds the canonical `Pune` stored
  at ingestion.
- `sort` is `recent` (most recently promoted/merged first, the
  default), `name` (A-Z) or `version` (most promotions first).
  Every order has the record ID as a tie-breaker, so paging is
  stable between requests.
- `limit` is 1-100 (default 20), `offset` starts at 0. Invalid
  values are `422`.

### Stats

```http
GET /api/v1/ingestion/golden-records/stats
```

```json
{
  "total": 3,
  "by_customer_type": {"business": 2, "individual": 1},
  "by_city": {"Pune": 2, "Mumbai": 1},
  "by_country": {"India": 3},
  "with_email": 3,
  "with_phone": 2,
  "with_gst_number": 1,
  "multi_source": 1,
  "total_promotions": 5
}
```

Beyond the breakdowns (records with no city/country are omitted
from those two, not reported under a null key), the `with_*`
counts show identity coverage, `multi_source` counts records
merged from more than one staging ingestion -- where
deduplication actually happened -- and `total_promotions` sums
`version` across all records.

## Which golden record? The golden key

Every golden record is keyed by the strongest normalised identity
field on the customer, using the same normalisers as duplicate
detection so "the same customer" means the same thing everywhere:

| Priority | Key | Example |
| --- | --- | --- |
| 1 | GSTIN, upper-cased | `gst:27AAPFU0939F1ZV` |
| 2 | Email, lower-cased | `email:ops@acme.example` |
| 3 | Phone, reduced to the 10-digit mobile | `phone:9876543210` |
| 4 | Source identity (no usable identity field) | `source:crm:C-42` |

The unique constraint on `golden_key`
(`uq_golden_record_key`) is what guarantees one golden record per
customer: promotion is an upsert on that key, so the first
promotion inserts and later ones update the same row. The
source-identity fallback means a record with no GSTIN, email or
phone still promotes exactly once, without colliding with other
identity-less records.

## Survivorship: which value wins?

Merging is **most-recent-approved-wins, field by field**:

- A non-empty incoming value replaces the golden record's value.
- An empty, `null` or blank incoming value **never overwrites** a
  known value -- a source that did not send a city has not told us
  the customer moved.
- A value identical to the current one is not a change.

Only `approved` records can be promoted. Approval is the trust
boundary: validation and duplicate checks flag problems, a
steward's approval is what makes a record eligible to become the
trusted version.

## Lineage and field sources

Two columns keep the golden record auditable:

- `source_ingestion_ids` -- every staging record that has
  contributed to this golden record, in promotion order.
- `field_sources` -- a map from field name to the ingestion ID
  that supplied its current value, so "where did this city come
  from?" always has an answer. Fields a promotion keeps retain
  their original source; only changed fields are re-attributed.

`version` counts promotions applied (1 on creation, +1 per later
promotion), and `promoted_by` records the most recent promoter.

## Idempotency

Re-promoting the same ingestion is safe -- a steward retrying after
a timeout cannot corrupt the golden record:

- the merge finds no changed fields (`changed_fields: []`),
- lineage is appended only when the ingestion is not already
  listed (the guard is in the upsert's SQL, so concurrent
  promotions cannot duplicate or lose lineage entries either),
- the same golden row is updated, never a second one created.

## Errors

- `404` -- no ingestion (or golden record) with that ID.
- `409` -- the ingestion is not `approved`; the detail names its
  current status. Approve it first (see
  [approval.md](approval.md)).
- `422` -- `promoted_by` missing, blank, or outside 2-100
  characters.
- `500` -- database failure; the client detail stays generic
  (`Database operation failed`) and the real error is in the logs.
