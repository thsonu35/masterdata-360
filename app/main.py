import logging

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestIdMiddleware
from app.core.security import auth_enabled
from app.database.session import engine
from app.api.v1.ingestion import router as ingestion_router

configure_logging(level=settings.LOG_LEVEL, json_logs=settings.LOG_JSON)

logger = logging.getLogger("app.main")

# Parse API_KEYS now so a malformed value fails at startup instead
# of on the first request, and make the auth posture obvious in
# the logs. Production without keys never gets this far -- settings
# refuse to load.
if auth_enabled():
    logger.info("API-key authentication enabled")
else:
    logger.warning(
        "API_KEYS is not set: ingestion API authentication is "
        "DISABLED (local development only)"
    )

app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Enterprise Master Data Management API",
)

app.add_middleware(RequestIdMiddleware)
register_error_handlers(app)

app.include_router(
    ingestion_router,
    prefix="/api/v1",
)


@app.get("/")
def root():
    return {
        "application": settings.APP_NAME,
        "status": "running",
    }


@app.get("/health")
def health_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "database": "connected",
        }

    except SQLAlchemyError:
        return {
            "status": "unhealthy",
            "database": "disconnected",
        }

