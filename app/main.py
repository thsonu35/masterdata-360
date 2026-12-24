import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse

from app.core.config import settings
from app.core.errors import register_error_handlers
from app.core.health import readiness
from app.core.logging import configure_logging
from app.core.metrics import registry as metrics_registry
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
    """Liveness: the process is up and answering.

    Deliberately dependency-free -- if this fails the orchestrator
    restarts the container, and restarting the API cannot fix a
    database outage.  Use /ready to decide whether to send traffic.
    """
    return {"status": "ok"}


@app.get("/ready")
def readiness_check():
    """Readiness: dependencies (the database) can serve traffic.

    Returns 503 when a dependency is down so load balancers and
    container healthchecks act on the status code, with a
    per-component breakdown in the body for humans.  The previous
    /health returned 200 even when the database was unreachable,
    which made it useless as a traffic gate.
    """
    ready, report = readiness(engine)
    return JSONResponse(
        status_code=200 if ready else 503,
        content=report,
    )



@app.get("/metrics")
def metrics():
    """Prometheus metrics for this process (see app/core/metrics.py).

    Public like /health and /ready so a scraper needs no API key;
    it exposes only aggregate counts and durations, never payloads
    or source-system names.  Restrict it at the network layer if
    even traffic shape is sensitive in your deployment.
    """
    return PlainTextResponse(
        metrics_registry.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
