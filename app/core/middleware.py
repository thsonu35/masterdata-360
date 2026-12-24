"""HTTP middleware: request IDs, access logging and metrics."""

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import request_id_var
from app.core.metrics import registry

logger = logging.getLogger("app.access")

REQUEST_ID_HEADER = "X-Request-ID"


def _route_template(request: Request) -> str:
    """Route template for metric labels, never the concrete URL.

    Labelling by concrete path would create a new time series per
    record ID; unmatched URLs (404 scans) share one label.
    """
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Assign every request an ID and log one access line per request.

    A client-supplied ``X-Request-ID`` is honoured so a call can be
    traced across services; otherwise a fresh UUID is generated. The ID
    is stored in a context variable (picked up by the logging filter),
    echoed back in the response header, and included in error responses.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(
            uuid.uuid4()
        )
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        # Scrapes of /metrics itself are not recorded, so the
        # counters describe application traffic, not the scraper.
        record_metrics = request.url.path != "/metrics"
        if record_metrics:
            registry.request_started()
        try:
            response = await call_next(request)
        except Exception:
            if record_metrics:
                registry.request_finished(
                    request.method,
                    _route_template(request),
                    500,
                    time.perf_counter() - started,
                )
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.exception(
                "request failed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": 500,
                    "duration_ms": duration_ms,
                },
            )
            request_id_var.reset(token)
            raise

        if record_metrics:
            registry.request_finished(
                request.method,
                _route_template(request),
                response.status_code,
                time.perf_counter() - started,
            )
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers[REQUEST_ID_HEADER] = request_id
        logger.info(
            "request completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        request_id_var.reset(token)
        return response
