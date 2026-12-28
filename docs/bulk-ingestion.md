# Bulk ingestion

`POST /api/v1/ingestion/customers/bulk` ingests many customer
records in one request and reports the outcome of each record
separately. It exists for source systems that export in batches:
one HTTP round trip instead of one per customer, without giving up
the single-record endpoint's validation, idempotency, duplicate
detection or API-key source binding.

## Request

```http
POST /api/v1/ingestion/customers/bulk
Content-Type: application/json
X-API-Key: <key issued to the records' source_system>
```

```json
{
  "records": [
    {
      "source_system": "crm",
      "source_record_id": "CUST-1001",
      "customer": {
        "customer_name": "Acme Traders",
        "email": "accounts@acme.example",
        "customer_type": "business"
      }
    },
    {
      "source_system": "crm",
      "source_record_id": "CUST-1002",
      "customer": {
        "customer_name": "Priya Sharma",
        "email": "priya@example.com",
        "customer_type": "individual"
      }
    }
  ]
}
```

Each entry has exactly the shape of a single-record
`POST /api/v1/ingestion/customers` body. At most
`BULK_INGESTION_MAX_RECORDS` records (default 100, configurable
between 1 and 1000) are accepted per request; a larger batch is
refused whole with `413` before anything is written, never
silently truncated. An empty `records` list is a `422`. Send
several batches for a larger load.

## Response

A processed batch always answers `200`, even when some records
were rejected — inspect the summary counts and the per-record
results:

```json
{
  "total": 2,
  "created": 1,
  "already_exists": 0,
  "rejected": 1,
  "failed": 0,
  "results": [
    {
      "index": 0,
      "status": "created",
      "source_system": "crm",
      "source_record_id": "CUST-1001",
      "ingestion_id": 42,
      "quality_status": "warning",
      "processing_status": "validated",
      "warnings": [
        {"field": "phone", "message": "Customer phone number is missing", "severity": "warning"}
      ],
      "duplicates": [],
      "errors": []
    },
    {
      "index": 1,
      "status": "rejected",
      "source_system": "crm",
      "source_record_id": "CUST-1002",
      "ingestion_id": null,
      "quality_status": null,
      "processing_status": null,
      "warnings": [],
      "duplicates": [],
      "errors": [
        {"field": "customer.email", "message": "value is not a valid email address"}
      ]
    }
  ]
}
```

Results are in submission order; `index` is the record's position
in the request. The counts always add up:
`created + already_exists + rejected + failed == total`.

## Per-record statuses

| Status           | Meaning                                                                 |
| ---------------- | ----------------------------------------------------------------------- |
| `created`        | Stored. `ingestion_id`, `quality_status`, `warnings` and any duplicate matches are included; probable duplicates land in `duplicate_review` (see [duplicates.md](duplicates.md)). |
| `already_exists` | A record with this `(source_system, source_record_id)` was already stored — including earlier in the same batch. The original `ingestion_id` is returned. |
| `rejected`       | The record was not stored: it failed validation, or its `source_system` does not match the caller's API key. `errors` lists each problem with its field path. |
| `failed`         | The database operation for this record failed and was rolled back. Other records are unaffected; retry this record. |

## Semantics worth knowing

- **Not all-or-nothing.** Records are processed independently, in
  order. A malformed record never discards its neighbours, and
  there is no batch-level transaction to roll back.
- **Safe to re-send.** Idempotency is per record, exactly as on
  the single-record endpoint, so retrying a whole batch after a
  network failure reports `already_exists` for the records that
  already landed instead of duplicating them.
- **Source binding applies per record.** With `API_KEYS`
  configured, records whose `source_system` differs from the
  key's system are `rejected` individually rather than failing
  the batch with `403`; see [security.md](security.md). A missing
  or invalid key still fails the whole request with `401`.
- **Data-quality warnings do not reject.** Missing or malformed
  optional fields produce `warnings` and a `warning`
  `quality_status` on an otherwise `created` record, as with
  single ingestion.
