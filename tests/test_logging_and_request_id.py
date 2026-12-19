import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.logging import (
    JsonFormatter,
    RequestIdFilter,
    request_id_var,
)
from app.core.middleware import REQUEST_ID_HEADER, RequestIdMiddleware


def make_record(message="hello", **extra):
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_emits_structured_fields():
    token = request_id_var.set("req-123")
    try:
        record = make_record(status_code=201, path="/api/v1/ingestion")
        RequestIdFilter().filter(record)
        payload = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)

    assert payload["message"] == "hello"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["request_id"] == "req-123"
    assert payload["status_code"] == 201
    assert payload["path"] == "/api/v1/ingestion"
    assert "timestamp" in payload


def test_json_formatter_without_request_context():
    record = make_record()
    RequestIdFilter().filter(record)
    payload = json.loads(JsonFormatter().format(record))
    assert payload["request_id"] is None


def make_client():
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.get("/ping")
    def ping():
        return {"request_id": request_id_var.get()}

    return TestClient(app)


def test_middleware_generates_request_id():
    response = make_client().get("/ping")
    assert response.status_code == 200
    header_id = response.headers[REQUEST_ID_HEADER]
    assert header_id
    # The ID visible inside the handler matches the response header.
    assert response.json()["request_id"] == header_id


def test_middleware_honours_client_request_id():
    response = make_client().get(
        "/ping", headers={REQUEST_ID_HEADER: "trace-abc-42"}
    )
    assert response.headers[REQUEST_ID_HEADER] == "trace-abc-42"
    assert response.json()["request_id"] == "trace-abc-42"


def test_request_id_cleared_after_request():
    make_client().get("/ping")
    assert request_id_var.get() is None
