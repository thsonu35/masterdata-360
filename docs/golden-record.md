# Golden-record promotion

Approval says a staged record is trusted; promotion is what turns it
into the single version of the customer downstream systems read --
the **golden record**, stored in `mdm_golden.customer_golden_record`
(created by Alembic migration `0003`; run `alembic upgrade head` --
`db/init.sql` only creates the staging schema). The rules live in
`app/services/golden.py` (pure logic), orchestration in
`app/services/promotion.py` (bulk batches in
`app/services/bulk_promotion.py`), persistence in
`app/repositories/golden.py`.

## Endpoints

```http
POST /api/v1/ingestion/customers/{ingestion_id}/promote
POST /api/v1/ingestion/customers/promote-bulk
GET  /api/v1/ingestion/golden-records
GET  /api/v1/ingestion/golden-records/stats
GET  /api/v1/ingestion/golden-records/export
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

## Bulk promotion

After a steward approves a queue of records, they can be promoted
in one request instead of one call per record:

```http
POST /api/v1/ingestion/customers/promote-bulk
```

```json
{ "ingestion_ids": [42, 43, 44], "promoted_by": "sonu" }
```

Like bulk ingestion, a batch is **not all-or-nothing**: IDs are
promoted independently, in the order given, and the response
carries a result per ID plus summary counts that always add up
to `total`:

```json
{
  "total": 3,
  "promoted": 1,
  "not_found": 1,
  "not_approved": 1,
  "duplicate": 0,
  "failed": 0,
  "results": [
    { "index": 0, "ingestion_id": 42, "status": "promoted",
      "golden_record_id": 7, "golden_key": "gst:27AAPFU0939F1ZV",
      "created": true, "changed_fields": ["city"], "version": 1 },
    { "index": 1, "ingestion_id": 43, "status": "not_found",
      "error": "Customer ingestion not found" },
    { "index": 2, "ingestion_id": 44, "status": "not_approved",
      "processing_status": "validated",
      "error": "cannot promote a record in status 'validated'; only 'approved' records can be promoted to a golden record" }
  ]
}
```

Per-record statuses:

- `promoted` -- merged into its golden record; the result
  carries the same `golden_record_id` / `golden_key` /
  `created` / `changed_fields` / `version` as single promotion.
- `not_found` -- no ingestion with that ID.
- `not_approved` -- the record exists but is not `approved`;
  `processing_status` names its current status.
- `duplicate` -- the ID already appeared earlier in this batch.
  It is promoted only once, so a repeated ID cannot bump a
  golden record's `version` twice for one steward action.
- `failed` -- a database error on that record alone; the rest
  of the batch still runs.

A processed batch always answers `200` -- inspect the counts
and results, fix the named records, and re-send just those
(re-promoting is idempotent, so re-sending the whole batch is
also safe). The batch is capped at `BULK_PROMOTION_MAX_RECORDS`
records (default 100, configurable 1-1000); an oversized batch
is refused whole with `413` before anything is written, and an
empty list or a non-positive ID is a `422`.

## Reading golden records: list, search, stats and export

Downstream systems and stewards read the golden table through
four endpoints. All of them sit behind the same API-key guard as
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

### Search performance

Substring search is the expensive shape: `ILIKE '%term%'` has a
leading wildcard, so an ordinary B-tree index cannot narrow it
down and every search would scan the whole golden table.
Migrations `0004` and `0005` index the read paths instead:

- `0004` enables the `pg_trgm` extension and adds a GIN trigram
  index (`gin_trgm_ops`) per searched column -- name, email,
  phone, city, country, GSTIN and golden key. PostgreSQL pulls
  trigrams out of the term, finds candidate rows through the
  indexes (bitmap-OR across the columns), then rechecks the
  `ILIKE` itself, so results are identical, just found faster.
  Terms shorter than three characters produce no trigrams and
  may still scan; that is expected, not a broken index.
- `0005` adds B-tree indexes for the rest of the query:
  expression indexes on `lower(city)` / `lower(country)` for the
  exact filters, and one index per sort order (`recent`, `name`,
  `version`) in the same column order and direction, ID
  tie-breaker included, so the first page is read in order
  rather than sorted from the whole filtered set. There is
  deliberately no `customer_type` index: with two values the
  planner would rarely pick it.

The trade-off is write cost: every promotion maintains these
indexes, so the golden table trades a little write time for
search that stays fast as it grows. On a small table the planner
may still choose a sequential scan -- that is it being right,
not the indexes failing. To check a real query:

```sql
EXPLAIN ANALYZE
SELECT * FROM mdm_golden.customer_golden_record
WHERE customer_name ILIKE '%acme%';
```

Look for a bitmap index scan on `ix_golden_record_name_trgm`
once the table is large enough for the planner to prefer it.
Creating the indexes on an already-large table takes a lock for
the build; run `alembic upgrade head` in a quiet window (see
[migrations.md](migrations.md)).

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

### Export (CSV / JSON download)

```http
GET /api/v1/ingestion/golden-records/export?format=csv&city=pune&sort=name
GET /api/v1/ingestion/golden-records/export?format=json&customer_type=business
```

Downloads the filtered set as a file
(`golden-records-YYYYMMDD-HHMMSS.csv` / `.json`, UTC) -- the way
out of the API for a steward's spreadsheet or a downstream system
that wants a snapshot. `format` is `csv` (the default) or `json`;
`search`, `customer_type`, `city`, `country` and `sort` mean
exactly what they mean on the list endpoint, so the file holds
the set the steward was looking at. There is no paging: the file
is capped at `GOLDEN_EXPORT_MAX_RECORDS` records (default 1000,
configurable 1-10000), and the response headers report the
outcome so truncation is never silent:

- `X-Export-Count` -- records in the file.
- `X-Export-Total` -- records matching the filters.
- `X-Export-Truncated` -- `true` when the cap cut the file short;
  narrow the filters (or raise the cap) and export again.

Both formats carry the same columns in the same order: `id`,
`golden_key`, `customer_name`, `email`, `phone`, `city`,
`country`, `gst_number`, `customer_type`,
`source_ingestion_ids`, `field_sources`, `version`,
`promoted_by`, `created_at`, `updated_at` (timestamps ISO 8601,
UTF-8). JSON keeps `source_ingestion_ids` as a list and
`field_sources` as an object; CSV flattens lineage to a
`;`-joined list (`1;2`) and field sources to a JSON string, and
renders missing values as empty cells. CSV cells a spreadsheet
would read as a formula (leading `=`, `+`, `-`, `@`, tab or
carriage return) are prefixed with an apostrophe -- customer
names are untrusted source-system input and must never become an
executable formula. An empty result is a header-only CSV (or `[]`
for JSON), not an error. Invalid `format`/`sort`/`customer_type`
values are `422`.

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

## Customer timeline

`GET /api/v1/ingestion/golden-records/{golden_record_id}/timeline`
joins a golden record back to its source ingestions for audit:

- `golden_record` -- the record itself, as the detail endpoint
  returns it.
- `sources` -- every lineage entry in contribution order
  (`position` 1 = first), with source system/record ID, quality
  and processing status, review audit fields, and
  `supplied_fields`: the golden fields whose current value came
  from that ingestion. A lineage ID whose staging record no
  longer exists is returned with `found: false` (and counted in
  `missing_source_count`), never silently dropped.
- `events` -- chronological history derived only from stored
  timestamps: `ingestion_received`, `ingestion_reviewed`,
  `golden_created` and, once a later promotion has merged in,
  `golden_updated`. Individual promotions are not separately
  timestamped, so no per-promotion events are invented.
- `source_count` / `missing_source_count` summarise the lineage.

Unknown golden-record IDs return `404`.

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
