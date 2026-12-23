"""Global error handlers with a consistent error envelope.

Every error response keeps FastAPI's familiar ``detail`` key (so existing
clients keep working) and adds an ``error`` object with a stable machine
code and the request ID, which clients can quote when reporting a
problem and operators can grep for in the structured logs.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var

logger = logging.getLogger("app.errors")


def _error_response(
    status_code: int, code: str, detail, headers: dict | None = None
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        headers=headers,
        content={
            "detail": detail,
            "error": {
                "code": code,
                "request_id": request_id_var.get(),
            },
        },
    )


async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    code = {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
    }.get(exc.status_code, "http_error")
    if exc.status_code >= 500:
        logger.error(
            "http error %s on %s %s: %s",
            exc.status_code,
            request.method,
            request.url.path,
            exc.detail,
        )
    # Preserve headers set on the exception (e.g. WWW-Authenticate
    # on a 401) -- dropping them would break clients that key off
    # them to know how to authenticate.
    return _error_response(
        exc.status_code, code, exc.detail, headers=exc.headers
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # exc.errors() can contain non-JSON values in "ctx"; keep only the
    # serialisable parts clients actually need.
    detail = [
        {
            "loc": list(error["loc"]),
            "msg": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors()
    ]
    return _error_response(422, "validation_error", detail)


async def unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    logger.exception(
        "unhandled error on %s %s", request.method, request.url.path
    )
    return _error_response(
        500, "internal_error", "Internal server error"
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(
        StarletteHTTPException, http_exception_handler
    )
    app.add_exception_handler(
        RequestValidationError, validation_exception_handler
    )
    app.add_exception_handler(Exception, unhandled_exception_handler)
