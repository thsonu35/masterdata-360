from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "MasterData 360"
    APP_ENV: str = "development"
    DEBUG: bool = False

    # Observability: structured (JSON) logs by default so log
    # aggregators can parse fields such as request_id and status.
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True

    # Per-source-system API keys, as comma-separated
    # "source_system:key" pairs, e.g. "crm:<key>,erp:<key>".
    # Clients send their key in the X-API-Key header. Empty means
    # authentication is disabled, which is only acceptable for
    # local development: production refuses to start without keys
    # (see the validator below). Keys belong in the environment or
    # a secret manager, never in source control. See
    # docs/security.md.
    API_KEYS: str = ""

    # Upper bound for one bulk-ingestion request. Each record is
    # validated, stored and duplicate-checked individually, so the
    # cap keeps a single request's latency and transaction count
    # predictable; larger loads should send several batches.
    # See docs/bulk-ingestion.md.
    BULK_INGESTION_MAX_RECORDS: int = Field(default=100, ge=1, le=1000)

    # Upper bound for one golden-record export file. The export is
    # built in memory as a single CSV/JSON download, so the cap
    # keeps response size and latency predictable; stewards narrow
    # with the search/filters (the response headers report the
    # filtered total and whether the file was truncated).
    # See docs/golden-record.md.
    GOLDEN_EXPORT_MAX_RECORDS: int = Field(default=1000, ge=1, le=10000)

    # Upper bound for one bulk-promotion request. Each record is
    # looked up, merged and upserted individually, so the cap
    # keeps a single request's latency and transaction count
    # predictable; larger approval queues should send several
    # batches. See docs/golden-record.md.
    BULK_PROMOTION_MAX_RECORDS: int = Field(default=100, ge=1, le=1000)

    DATABASE_HOST: str
    DATABASE_PORT: int = 5432
    DATABASE_NAME: str
    DATABASE_USER: str
    DATABASE_PASSWORD: str
    DATABASE_SSLMODE: str = "require"

    @model_validator(mode="after")
    def _require_api_keys_in_production(self):
        # Fail closed: a production deployment must never come up
        # with the ingestion API open to anyone who can reach it.
        if self.APP_ENV.strip().lower() in {"production", "prod"} and not self.API_KEYS.strip():
            raise ValueError("API_KEYS must be set when APP_ENV is production")
        return self

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=True, extra="ignore"
    )


settings = Settings()
