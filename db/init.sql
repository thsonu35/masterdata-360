-- MasterData 360 staging schema.
-- Runs automatically on first start of the docker-compose PostgreSQL
-- service (mounted into /docker-entrypoint-initdb.d/). Safe to re-run:
-- every statement is idempotent.
--
-- Schema changes after first boot belong in Alembic revisions under
-- migrations/versions/ (see docs/migrations.md), not here. This file
-- must stay identical to the baseline revision 0001; a database
-- created from it should be stamped `alembic stamp 0001` and then
-- upgraded with `alembic upgrade head` for later revisions.

CREATE SCHEMA IF NOT EXISTS mdm_staging;

CREATE TABLE IF NOT EXISTS mdm_staging.customer_ingestion (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_system     VARCHAR(100) NOT NULL,
    source_record_id  VARCHAR(100) NOT NULL,
    raw_payload       JSONB NOT NULL,
    quality_status    VARCHAR(20) NOT NULL DEFAULT 'pending',
    processing_status VARCHAR(30) NOT NULL DEFAULT 'received',
    validation_warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    received_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at      TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_customer_source_record
        UNIQUE (source_system, source_record_id),
    CONSTRAINT chk_quality_status
        CHECK (quality_status IN ('pending', 'passed', 'warning', 'failed')),
    CONSTRAINT chk_processing_status
        CHECK (processing_status IN (
            'received', 'validated', 'duplicate_review',
            'pending_approval', 'approved', 'rejected', 'failed'
        ))
);

-- Supports the filtered list endpoint (source / quality / processing).
CREATE INDEX IF NOT EXISTS ix_customer_ingestion_source_system
    ON mdm_staging.customer_ingestion (source_system);
CREATE INDEX IF NOT EXISTS ix_customer_ingestion_quality_status
    ON mdm_staging.customer_ingestion (quality_status);
CREATE INDEX IF NOT EXISTS ix_customer_ingestion_processing_status
    ON mdm_staging.customer_ingestion (processing_status);
