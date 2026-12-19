import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.errors import register_error_handlers
from app.core.middleware import REQUEST_ID_HEADER, RequestIdMiddleware


class Payload(BaseModel):
    name: str = Field(min_length=2)


@pytest.fixture()
def client():
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    register_error_handlers(app)

    @app.get("/missing")
    def missing():
        raise HTTPException(status_code=404, detail="Customer not found")

    @app.post("/items")
    def create_item(payload: Payload):
        return {"name": payload.name}

    @app.get("/boom")
    def boom():
        raise RuntimeError("database credentials leaked in message")

    return TestClient(app, raise_server_exceptions=False)


def test_http_error_envelope_keeps_detail_and_adds_code(client):
    response = client.get(
        "/missing", headers={REQUEST_ID_HEADER: "req-404"}
    )
    assert response.status_code == 404
    body = response.json()
    assert body["detail"] == "Customer not found"
    assert body["error"] == {"code": "not_found", "request_id": "req-404"}
    assert response.headers[REQUEST_ID_HEADER] == "req-404"


def test_validation_error_envelope(client):
    response = client.post("/items", json={"name": "x"})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["request_id"]
    assert body["detail"][0]["loc"] == ["body", "name"]
    assert body["detail"][0]["type"] == "string_too_short"


def test_unhandled_error_is_generic_and_logged(client, caplog):
    with caplog.at_level("ERROR", logger="app.errors"):
        response = client.get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["detail"] == "Internal server error"
    assert body["error"]["code"] == "internal_error"
    # Internal exception details never reach the client...
    assert "credentials" not in response.text
    # ...but are logged server-side for debugging.
    assert "unhandled error on GET /boom" in caplog.text


def test_unknown_route_uses_envelope(client):
    response = client.get("/no-such-route")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
