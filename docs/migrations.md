# Database migrations

Schema changes for the `mdm_staging` staging area are managed with
[Alembic](https://alembic.sqlalchemy.org/). Revisions live in
`migrations/versions/`; `migrations/env.py` wires Alembic to the
SQLAlchemy models in `app/models/`.

## Which database do migrations target?

`migrations/env.py` resolves the connection URL in this order:

1. The `DATABASE_URL` environment variable, if set (useful in CI or
   one-off containers), e.g.
   `DATABASE_URL=postgresql+psycopg://user:pass@host:5432/masterdata360`
2. Otherwise the same `DATABASE_HOST` / `DATABASE_PORT` /
   `DATABASE_NAME` / `DATABASE_USER` / `DATABASE_PASSWORD` /
   `DATABASE_SSLMODE` settings the API uses (see `.env.example`), so
   migrations always hit the database the app would.

Credentials are never stored in `alembic.ini`.

## Applying migrations

```bash
pip install -r requirements.txt

alembic current          # revision the database is on now
alembic upgrade head     # apply every pending revision
alembic downgrade -1     # roll back one revision
alembic history          # list revisions, newest last
```

To preview the SQL without touching a database:

```bash
alembic upgrade head --sql
```

## Databases created by db/init.sql (docker compose)

`db/init.sql` still runs on the first start of a fresh
docker-compose volume and creates the same schema and table as the
baseline revision (`0001`). Alembic does not know about that table
until the database is *stamped* — recorded as already being at a
revision without running it:

```bash
# One-time, for a database whose table came from db/init.sql.
# init.sql creates the baseline table, so stamp 0001 -- NOT head --
# then apply every later revision (0002 adds the review columns):
alembic stamp 0001
alembic upgrade head
```

Do **not** run `alembic upgrade head` against an unstamped
init.sql database: the baseline would try to create a table that
already exists and fail. Stamping `0001` is safe because the baseline
migration and `db/init.sql` are kept identical, and baseline + later
revisions are kept identical to the SQLAlchemy model, by
`tests/test_migration_metadata_parity.py`.

For a brand-new database with no table yet, skip the stamp and just
run `alembic upgrade head`.

## Creating a new revision

1. Change the model in `app/models/` first.
2. Autogenerate the revision:

   ```bash
   alembic revision --autogenerate -m "describe the change"
   ```

3. **Read the generated file before committing it.** Autogenerate
   does not detect everything (for example column renames look like
   drop + add, and server-default changes need
   `compare_server_default`, which is enabled in `env.py`). Check
   that `upgrade()` and `downgrade()` are exact inverses.
4. Apply it locally with `alembic upgrade head`, run `pytest`, and
   commit the model change and the revision together.

## Revisions so far

- `0001` -- baseline: `mdm_staging.customer_ingestion` (identical
  to `db/init.sql`).
- `0002` -- review columns (`reviewed_by`, `review_note`,
  `reviewed_at`) for the approval workflow.
- `0003` -- `mdm_golden.customer_golden_record`, the golden-record
  table in its own schema.
- `0004` -- `pg_trgm` extension plus a GIN trigram index per
  golden-record search column (substring `ILIKE` search).
- `0005` -- B-tree indexes for the golden-record city/country
  filters and the three list sort orders.

One operational note on `0004`: `CREATE EXTENSION` needs a
privileged role on some managed PostgreSQL services. If the
upgrade fails there, have an admin run
`CREATE EXTENSION IF NOT EXISTS pg_trgm;` once, then re-run
`alembic upgrade head` -- the revision itself is unchanged
because it also uses `IF NOT EXISTS`. Downgrading past `0004`
drops the trigram indexes but leaves the extension installed on
purpose: it is database-wide and other objects may use it.
Building the `0004`/`0005` indexes on an already-large golden
table locks writes for the build, so apply them in a quiet
window.

Notes:

- Tables live in the `mdm_staging` schema, so `env.py` enables
  `include_schemas`; always pass `schema="mdm_staging"` in
  hand-written revisions.
- The `alembic_version` bookkeeping table intentionally stays in
  the `public` schema: Alembic creates it before the first
  migration runs, when `mdm_staging` may not exist yet.
- Never edit a revision that has already been applied anywhere;
  add a new revision instead.
