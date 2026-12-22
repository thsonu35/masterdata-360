# Approval workflow

Staged customer records need a steward decision before they can be
promoted to a golden record. The workflow is a small state machine
over `processing_status` (`app/services/approval.py`):

```text
validated ──────────────┐
duplicate_review ───────┼─► pending_approval ─► approved
rejected ───────────────┘          │
                                   └──────────► rejected
```

## Endpoints

```http
POST /api/v1/ingestion/customers/{ingestion_id}/submit-approval
POST /api/v1/ingestion/customers/{ingestion_id}/approve
POST /api/v1/ingestion/customers/{ingestion_id}/reject
```

Every action takes a JSON body naming the steward, so each decision
is attributable in the audit columns (`reviewed_by`, `review_note`,
`reviewed_at`, added by migration `0002`):

```json
{ "reviewed_by": "sonu", "note": "GSTIN verified against the invoice" }
```

`note` is optional for submit/approve and **required for reject** —
a rejection without a reason gives the source system nothing to fix.

## Rules

| Action | Allowed from | Moves to |
| --- | --- | --- |
| submit | `validated`, `duplicate_review`, `rejected` | `pending_approval` |
| approve | `validated`, `duplicate_review`, `pending_approval` | `approved` |
| reject | `validated`, `duplicate_review`, `pending_approval` | `rejected` |

- A steward may decide directly from `validated` or
  `duplicate_review`; the explicit submit step is for queues where
  submission and decision are different people.
- `approved` is terminal. An approved record is never silently
  un-approved — it is superseded by a new ingestion.
- A `rejected` record can be resubmitted once the source data is
  fixed; resubmitting clears `processed_at`.
- `received` and `failed` are ingestion-internal states; no approval
  action is allowed from them.
- Approving or rejecting stamps `processed_at`.

## Errors

- `404` — no ingestion with that ID.
- `409` — the record's current status does not allow the action.
  The detail names the current status and the statuses the action is
  allowed from. A `409` also covers losing a race: the status check
  is part of the `UPDATE ... WHERE` clause, so if another steward
  acted first, the second action matches no row instead of
  overwriting the first decision.
- `422` — missing `reviewed_by`, or a reject without a `note`.

## Finding work

Use the filtered list endpoint as the steward queue, for example
`GET /api/v1/ingestion/customers?processing_status=pending_approval`
or `?processing_status=duplicate_review`.
