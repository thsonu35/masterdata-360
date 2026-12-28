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
