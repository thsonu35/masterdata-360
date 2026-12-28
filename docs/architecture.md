# Architecture

MasterData 360 moves a customer record through five stages --
staging, validation, duplicate detection, approval and golden-record
promotion -- each stage narrowing what downstream systems have to
trust. Nothing reaches the golden record without passing every
stage before it.

## The flow

```text
 source systems (CRM, ERP, web forms, ...)
        │  POST /api/v1/ingestion/customers[/bulk]
        ▼
 ┌──────────────────── mdm_staging ────────────────────┐
 │  customer_ingestion  (raw payload kept as JSONB)     │
 │                                                      │
 │  1. staging      idempotent insert on                │
 │                  (source_system, source_record_id)   │
 │  2. validation   data-quality checks ->              │
 │                  quality_status + warnings           │
 │  3. dedup        normalised email / phone / GSTIN    │
 │                  scoring; probable duplicates are    │
 │                  flagged duplicate_review            │
 │  4. approval     steward submit / approve / reject   │
 │                  (guarded state machine, audited)    │
 └──────────────────────────┬───────────────────────────┘
                            │  POST .../customers/{id}/promote
                            │  (approved records only)
                            ▼
 ┌──────────────────── mdm_golden ─────────────────────┐
 │  5. golden       customer_golden_record              │
 │                  one row per customer, keyed by     │
 │                  golden_key, survivorship-merged,   │
 │                  with lineage + field sources       │
 └──────────────────────────────────────────────────────┘
        │
        ▼
 downstream systems read the golden record
```

## Schemas: staging vs golden

The two PostgreSQL schemas make the trust boundary explicit:

- **`mdm_staging`** holds `customer_ingestion`: every record as it
  arrived, raw payload retained as JSONB for audit and
  reprocessing. Staging is raw and disposable -- records here may
  be incomplete, duplicated or rejected. Created by
  `db/init.sql` (docker compose) and Alembic migrations
  `0001`-`0002`.
- **`mdm_golden`** holds `customer_golden_record`: one row per
  real-world customer, the version downstream systems read. Only
  approved records are promoted into it, merged by survivorship
  rules. Created by Alembic migration `0003` -- run
  `alembic upgrade head`; `db/init.sql` does not create it.

## Module map

The code is layered so rules stay testable without a database and
the HTTP layer stays thin:

| Layer | Modules | Responsibility |
| --- | --- | --- |
| API | `app/api/v1/ingestion.py` | HTTP contract: routes, status codes (404/409/422/500), logging. No business rules. |
| Schemas | `app/schemas/ingestion.py` | Pydantic request/response models; canonicalisation at the boundary. |
| Services | `app/services/ingestion.py`, `data_quality.py` | Validation and data-quality rules. |
| | `app/services/duplicates.py` | Identity normalisers and duplicate scoring. |
| | `app/services/approval.py` | Approval state machine (pure logic). |
| | `app/services/golden.py` | Golden key, survivorship merge, promotion guard (pure logic). |
| | `app/services/promotion.py` | Promotion orchestration: guard, key, merge, upsert. |
| | `app/services/bulk.py` | Per-record bulk ingestion. |
| Repositories | `app/repositories/ingestion.py` | Staging persistence: idempotent insert, reads, stats, guarded approval updates. |
| | `app/repositories/golden.py` | Golden persistence: upsert on `golden_key`, SQL lineage append. |
| Models | `app/models/ingestion.py`, `golden.py` | SQLAlchemy models for the two schemas. |
| Core | `app/core/` | Config, API-key security, logging, middleware, errors, health, metrics. |
| Database | `app/database/` | Read/write engines and session dependencies (reads run read-only). |

Two conventions keep the layers honest:

- **Pure rules, thin shells.** State machines, scoring and
  survivorship are plain functions with no database or HTTP
  imports, so they are unit-tested directly; services orchestrate
  them, repositories only persist, and the API only translates
  outcomes to status codes.
- **Guards in SQL, not just in Python.** Idempotency
  (`uq_customer_source_record`), one-golden-record-per-customer
  (`uq_golden_record_key`), approval transitions (status checked in
  the `UPDATE ... WHERE` clause) and lineage appends (jsonb
  containment check) are all enforced by the database statement
  itself, so concurrent stewards and retries cannot break the
  invariants.

## Further reading

- [data-quality.md](data-quality.md) -- validation rules and warnings
- [duplicates.md](duplicates.md) -- duplicate scoring and flagging
- [approval.md](approval.md) -- the approval state machine
- [golden-record.md](golden-record.md) -- promotion, survivorship, lineage
- [bulk-ingestion.md](bulk-ingestion.md) -- batch ingestion
- [security.md](security.md) -- per-source-system API keys
- [migrations.md](migrations.md) -- Alembic workflow
- [observability.md](observability.md) -- health, readiness, metrics
- [ci.md](ci.md) -- lint, coverage and CI setup
