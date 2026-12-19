
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):

    APP_NAME: str = "MasterData 360"
    APP_ENV: str = "development"
    DEBUG: bool = False

    # Observability: structured (JSON) logs by default so log
    # aggregators can parse fields such as request_id and status.
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True

    DATABASE_HOST: str
    DATABASE_PORT: int = 5432
    DATABASE_NAME: str
    DATABASE_USER: str
    DATABASE_PASSWORD: str
    DATABASE_SSLMODE: str = "require"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )


settings = Settings()
