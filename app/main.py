from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestIdMiddleware
from app.database.session import engine
from app.api.v1.ingestion import router as ingestion_router

configure_logging(level=settings.LOG_LEVEL, json_logs=settings.LOG_JSON)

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

