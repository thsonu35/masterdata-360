# MasterData 360

MasterData 360 is a FastAPI service for ingesting customer master data from
external source systems into a PostgreSQL staging area. Each record is
validated for basic data quality, stored with its original payload, and
deduplicated by source system and source record ID, so retries from an
upstream system are safe and idempotent.

## Features

- **Customer ingestion API** — accept customer records from any source system
  over a single REST endpoint, or in batches with per-record results
  (see [docs/bulk-ingestion.md](docs/bulk-ingestion.md)).
- **Idempotent writes** — a unique constraint on
  `(source_system, source_record_id)` means re-sending the same record
  returns the existing ingestion instead of creating a duplicate.
- **Data-quality checks** — missing contact details, malformed phone or
  GST numbers and disposable email domains are reported as warnings with
  a `quality_status` of `passed` or `warning`, without rejecting the
  record outright; customer names and cities are normalised to one
  canonical spelling (`Bangalore` -> `Bengaluru`) at ingestion. See
  [docs/data-quality.md](docs/data-quality.md).
- **Raw payload retention** — the original request is stored as JSONB in
  PostgreSQL for auditability and later reprocessing.
- **Read/write separation** — a read-only engine (enforced with
  `default_transaction_read_only=on`) serves reads and health checks, while
  ingestion writes go through a separate engine.
- **Filtered reads** — list ingestions newest-first with pagination and
  optional `source_system`, `quality_status` and `processing_status`
  filters, or fetch a single record by ID.
- **Duplicate detection** — new records are matched against existing
  customers on normalised email, phone and GSTIN; probable duplicates
  are flagged `duplicate_review` instead of flowing straight through.
  See [docs/duplicates.md](docs/duplicates.md).
- **Approval workflow** — stewards submit, approve or reject staged
  records through a guarded state machine; every decision records who
  acted, when, and why. See [docs/approval.md](docs/approval.md).
- **Golden-record promotion** — approved records are promoted into a
  single trusted record per customer (`mdm_golden` schema, migration
  `0003`), matched on a normalised GSTIN/email/phone key and merged
  most-recent-approved-wins with full lineage and per-field sources.
  See [docs/golden-record.md](docs/golden-record.md) and
  [docs/architecture.md](docs/architecture.md) for the end-to-end flow.
- **API-key authentication** — one key per source system, sent as
  `X-API-Key`; a key can only write records for its own system, and
  production refuses to start without keys. See
  [docs/security.md](docs/security.md).
- **Ingestion stats** — aggregate counts by quality status, processing
  status and source system for a quick data-quality overview.
- **Structured logging** — JSON logs with a per-request `request_id`,
  access logs and a consistent error envelope.
- **Docker stack** — `docker compose up --build` runs the API and
  PostgreSQL together and creates the staging schema automatically.
- **Database migrations** — Alembic revisions manage the staging and
  golden schemas (`0003` creates `mdm_golden`, `0004`/`0005` add the
  golden-record search, filter and sort indexes); see
  [docs/migrations.md](docs/migrations.md).
- **Health, readiness and metrics** — dependency-free liveness at
  `/health`, database readiness at `/ready` (503 when down) and
  Prometheus metrics at `/metrics`; see
  [docs/observability.md](docs/observability.md).

## Tech stack

- Python 3.12, FastAPI, Pydantic v2
- SQLAlchemy 2.0 with psycopg 3, Alembic for migrations
- PostgreSQL (JSONB staging table in the `mdm_staging` schema)

## Project structure

```text
app/
├── main.py                  # FastAPI app, root and health endpoints
├── api/v1/ingestion.py      # HTTP layer: ingest, list/filter, stats
├── schemas/ingestion.py     # Pydantic request/response models
├── services/ingestion.py    # Data-quality validation rules
├── repositories/ingestion.py# DB access: idempotent insert, reads, stats
├── models/ingestion.py      # SQLAlchemy model for the staging table
├── core/                    # Config, JSON logging, middleware, errors
└── database/                # Read/write engines, sessions, dependencies
db/
└── init.sql                 # Staging schema, created by docker compose
migrations/                  # Alembic revisions for mdm_staging
docs/migrations.md           # Migration guide (upgrade, stamp, generate)
tests/                       # Validation, read API, filters, stats,
                             # logging/request-id and error-handler tests
Dockerfile                   # API image (non-root, healthcheck)
docker-compose.yml           # API + PostgreSQL local stack
```

## Getting started

### Option A: Docker (recommended)

```bash
docker compose up --build
```

This starts PostgreSQL, creates the `mdm_staging.customer_ingestion`
table from `db/init.sql`, and serves the API at
<http://127.0.0.1:8000/docs>. Local defaults are used for the database
credentials; override them with `POSTGRES_DB`, `POSTGRES_USER` and
`POSTGRES_PASSWORD` in a `.env` file.

Both services restart automatically (`unless-stopped`) and carry
healthchecks: PostgreSQL is probed with `pg_isready`, and the API's
`/ready` endpoint also queries the database, so an unhealthy API
container usually means the database connection is the problem.

Day-to-day commands:

```bash
docker compose ps            # service + health status
docker compose logs -f api   # follow API logs (JSON, with request_id)
docker compose down          # stop, keeping the pgdata volume
docker compose down -v       # stop and delete the database volume
```

Two things worth knowing:

- `db/init.sql` only runs the first time the `pgdata` volume is
  created. After changing it, either apply the change manually with
  `psql` or reset the volume with `docker compose down -v` (which
  deletes all local data).
- Changing `POSTGRES_PASSWORD` in `.env` after the first start does
  not change the password inside the existing volume; the API and
  database would then disagree and `/ready` would report the
  database as `down` (HTTP 503). Reset the volume or update the role password in
  PostgreSQL to match.

### Option B: Run locally

#### 1. Install dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

#### 2. Configure the database connection

Copy the example environment file and fill in your PostgreSQL details:

```bash
cp .env.example .env
```

| Variable            | Description                              |
| ------------------- | ---------------------------------------- |
| `DATABASE_HOST`     | PostgreSQL host                          |
| `DATABASE_PORT`     | PostgreSQL port (default `5432`)         |
| `DATABASE_NAME`     | Database name                            |
| `DATABASE_USER`     | Database user                            |
| `DATABASE_PASSWORD` | Database password                        |
| `DATABASE_SSLMODE`  | SSL mode, e.g. `require` or `prefer`     |
| `API_KEYS`          | `source_system:key` pairs, comma-separated (see [docs/security.md](docs/security.md)) |
| `BULK_INGESTION_MAX_RECORDS` | Max records per bulk-ingestion request, 1–1000 (default `100`) |
| `BULK_PROMOTION_MAX_RECORDS` | Max records per bulk-promotion request, 1–1000 (default `100`) |
| `GOLDEN_EXPORT_MAX_RECORDS` | Max records per golden-record export file, 1–10000 (default `1000`) |

The staging table is expected at `mdm_staging.customer_ingestion` with a
unique constraint named `uq_customer_source_record` on
`(source_system, source_record_id)`. Create it with Alembic:

```bash
alembic upgrade head
```

If the table already exists because `db/init.sql` created it (for
example a docker-compose database), run `alembic stamp 0001` once and then
`alembic upgrade head`. See [docs/migrations.md](docs/migrations.md) for details.

#### 3. Run the API

```bash
uvicorn app.main:app --reload
```

Interactive API docs are then available at <http://127.0.0.1:8000/docs>.

## API

### Ingest a customer

```http
POST /api/v1/ingestion/customers
Content-Type: application/json
```

```json
{
  "source_system": "crm",
  "source_record_id": "CUST-1001",
  "customer": {
    "customer_name": "Acme Traders",
    "email": "accounts@acme.example",
    "phone": "+91 98765 43210",
    "city": "Pune",
    "country": "India",
    "gst_number": "27ABCDE1234F1Z5",
    "customer_type": "business"
  }
}
```

Response (`201 Created`):

```json
{
  "status": "created",
  "message": "Customer ingestion saved successfully",
  "ingestion_id": 42,
  "source_system": "crm",
  "quality_status": "passed",
  "warnings": []
}
```

Sending the same `source_system` and `source_record_id` again returns
`"status": "already_exists"` with the original `ingestion_id`. Records with
missing or malformed optional fields are still accepted, with
`"quality_status": "warning"` and a `warnings` list describing each issue.

### Bulk ingestion

```http
POST /api/v1/ingestion/customers/bulk
Content-Type: application/json
```

Send `{"records": [ ... ]}` where each entry has the single-record
shape above. The batch is not all-or-nothing: every record is
validated and stored independently and gets its own result
(`created`, `already_exists`, `rejected` or `failed`) alongside
summary counts, so re-sending a batch is safe. Batches are capped
by `BULK_INGESTION_MAX_RECORDS` (default 100; oversized batches get
`413`). See [docs/bulk-ingestion.md](docs/bulk-ingestion.md).

### List and filter ingestions

```http
GET /api/v1/ingestion/customers?source_system=crm&quality_status=warning&limit=20&offset=0
GET /api/v1/ingestion/customers/{ingestion_id}
```

The list endpoint returns `{items, total, limit, offset}` newest-first.
`source_system`, `quality_status` (`pending`, `passed`, `warning`,
`failed`) and `processing_status` (`received`, `validated`,
`duplicate_review`, `pending_approval`, `approved`, `rejected`, `failed`)
are optional exact-match filters, and `total` counts the filtered set.

### Ingestion stats

```http
GET /api/v1/ingestion/stats
```

Returns the total record count plus breakdowns by quality status,
processing status and source system:

```json
{
  "total": 5,
  "by_quality_status": {"passed": 3, "warning": 2},
  "by_processing_status": {"validated": 5},
  "by_source_system": {"crm": 4, "erp": 1}
}
```

### Duplicate check

```http
GET /api/v1/ingestion/customers/{ingestion_id}/duplicates
```

Returns other records that look like the same customer, scored by
matched email (30), phone (30) and GSTIN (50): 50+ is a *probable*
duplicate, 30–49 a *possible* one. The same check runs automatically
at ingestion — a probable match sets the new record's
`processing_status` to `duplicate_review` and lists the matches in
the response. Nothing is merged automatically; see
[docs/duplicates.md](docs/duplicates.md).

### Approval workflow

```http
POST /api/v1/ingestion/customers/{ingestion_id}/submit-approval
POST /api/v1/ingestion/customers/{ingestion_id}/approve
POST /api/v1/ingestion/customers/{ingestion_id}/reject
```

Each action takes `{"reviewed_by": "...", "note": "..."}` (`note` is
required when rejecting) and returns the previous and new
`processing_status`. Invalid transitions — for example approving an
already `approved` record — return `409`. See
[docs/approval.md](docs/approval.md) for the full state machine.

### Golden-record promotion

```http
POST /api/v1/ingestion/customers/{ingestion_id}/promote
POST /api/v1/ingestion/customers/promote-bulk
GET /api/v1/ingestion/golden-records?search=acme&customer_type=business&limit=20&offset=0
GET /api/v1/ingestion/golden-records/stats
GET /api/v1/ingestion/golden-records/export?format=csv&city=pune
GET /api/v1/ingestion/golden-records/{golden_record_id}
GET /api/v1/ingestion/golden-records/{golden_record_id}/timeline
```

Promotion takes `{"promoted_by": "..."}` and merges an `approved`
record into its golden record — created on first promotion, updated
in place afterwards — returning the `golden_record_id`,
`golden_key`, whether it was `created`, the `changed_fields` and the
new `version`. Promoting a record that is not `approved` returns
`409`; re-promoting the same record is safe and duplicates no
lineage. A queue of approved records can be promoted in one
`promote-bulk` call (`{"ingestion_ids": [...], "promoted_by":
"..."}`): each ID gets its own result (`promoted`, `not_found`,
`not_approved`, `duplicate`, `failed`) with summary counts, one
bad record never blocks the rest, and batches over
`BULK_PROMOTION_MAX_RECORDS` are refused whole with `413`. Golden records are read back through the list endpoint
(free-text `search` across name/email/phone/city/country/GSTIN/
golden key, exact `customer_type`/`city`/`country` filters,
`sort=recent|name|version`, `{items, total, limit, offset}` paging)
the stats endpoint (totals, breakdowns, identity coverage and
multi-source merges), the timeline endpoint (lineage sources in
contribution order with the fields each supplied, plus a
chronological event list) and the export endpoint (the same filtered
set as a CSV or JSON download, capped by
`GOLDEN_EXPORT_MAX_RECORDS`, with `X-Export-*` headers reporting
truncation). The golden table lives in the `mdm_golden`
schema created by migration `0003` (`alembic upgrade head`). See
[docs/golden-record.md](docs/golden-record.md) for the key priority,
survivorship rules and lineage, and
[docs/architecture.md](docs/architecture.md) for how staging,
validation, dedup, approval and promotion fit together.

### Authentication

When `API_KEYS` is configured, every ingestion endpoint requires
the caller's per-source-system key in the `X-API-Key` header:

```http
POST /api/v1/ingestion/customers
X-API-Key: <key issued to the payload's source_system>
```

Missing or unknown keys return `401`; a valid key writing for a
different `source_system` returns `403`. Without `API_KEYS`,
authentication is disabled for local development only — production
(`APP_ENV=production`) refuses to start without keys. See
[docs/security.md](docs/security.md) for key generation, rotation
and handling.

### Health, readiness and metrics

```http
GET /health   # liveness: process up, no dependency checks
GET /ready    # readiness: 200 when the database answers, else 503
GET /metrics  # Prometheus counters/durations per route
```

See [docs/observability.md](docs/observability.md) for the response
shapes, metric catalogue and scrape configuration.

## Running tests

```bash
pip install -r requirements-dev.txt
make check      # ruff lint + full test suite
make coverage   # tests with branch coverage (90% floor)
```

Lint (ruff), formatting and coverage are configured in `pyproject.toml`;
see [docs/ci.md](docs/ci.md) for the CI checks and the one workflow file
the repository owner still needs to add.

The test suite covers validation rules, the read/filter/stats endpoints,
API-key authentication (parsing, 401/403 enforcement, source-system
binding), the approval state machine and its endpoints,
structured logging, request-id propagation, error handling,
liveness/readiness probes, Prometheus metrics and the
Docker assets (Dockerfile, compose file and schema-init script) and
the Alembic migrations (revision graph, offline upgrade/downgrade SQL
and parity between the baseline migration, the model and
`db/init.sql`), and runs without a database connection.

## Roadmap

- Per-user steward accounts and read-scoping per source system
