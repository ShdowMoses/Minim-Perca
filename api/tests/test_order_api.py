from contextlib import contextmanager
from unittest.mock import Mock
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app import uploads
from app.main import app
from app.routers import orders
from app.schemas.order import OrderDraft
from app.tools.parse_order import MAX_IMAGE_BYTES, ParseOrderError


@pytest.fixture
def client(signing, stub_limits):
    uid = uuid4()
    db = Mock()
    db.in_transaction = False

    @contextmanager
    def transaction(subject):
        assert subject == uid
        db.in_transaction = True
        try:
            yield db.cursor
        finally:
            db.in_transaction = False

    db.transaction.side_effect = transaction
    db.cursor.fetchone.return_value = ("owner", uuid4())
    with TestClient(app) as client:
        app.state.db = db  # lifespan mengosongkan state ini saat TestClient ditutup
        client.headers["Authorization"] = "Bearer " + signing.sign(uid)
        yield client


def test_text_and_photo_reach_parse_order(client, monkeypatch):
    received = []

    def fake(text, image):
        assert not app.state.db.in_transaction
        received.append((text, image))
        return OrderDraft(fabric_type="Combed 30s")

    monkeypatch.setattr(orders, "parse_order", fake)
    res = client.post("/orders/parse", data={"text": "kaos 10"}, files={"photo": ("nota.jpg", b"isi foto")})
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    assert res.json()["fabric_type"] == "Combed 30s"
    assert received == [("kaos 10", b"isi foto")]


def test_empty_order_is_400(client):
    assert client.post("/orders/parse").status_code == 400


def test_gemini_failure_is_502(client, monkeypatch):
    def fail(text, image):
        raise ParseOrderError("coba lagi")

    monkeypatch.setattr(orders, "parse_order", fail)
    assert client.post("/orders/parse", data={"text": "x"}).status_code == 502


@pytest.mark.parametrize("kind", ["missing", "invalid", "expired", "anonymous", "wrong_role"])
def test_unauthorized_before_body_db_or_gemini(client, signing, monkeypatch, kind):
    monkeypatch.setattr(orders, "parse_order", lambda *a: pytest.fail("Unexpected Gemini"))
    monkeypatch.setattr(uploads._LimitedRequest, "form", lambda *a, **kw: pytest.fail("Unexpected form"))
    client.headers.pop("Authorization")
    if kind != "missing":
        claims = {"expired": {"exp": 1}, "anonymous": {"is_anonymous": True},
                  "wrong_role": {"role": "service_role"}}
        token = "bad" if kind == "invalid" else signing.sign(uuid4(), override=claims[kind])
        client.headers["Authorization"] = "Bearer " + token
    res = client.post("/orders/parse", data={"text": "test"})
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"
    app.state.db.transaction.assert_not_called()


@pytest.mark.parametrize("role", [None, ("cutter",)])
def test_owner_required(client, monkeypatch, role):
    app.state.db.cursor.fetchone.return_value = role
    monkeypatch.setattr(orders, "parse_order", lambda *a: pytest.fail("Unexpected Gemini"))
    res = client.post("/orders/parse?role=owner", headers={"X-Role": "owner"}, data={"text": "test"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == ("OWNER_REQUIRED" if role else "PROFILE_REQUIRED")


def test_no_database_or_failure(client, monkeypatch):
    monkeypatch.setattr(orders, "parse_order", lambda *a: pytest.fail("Unexpected Gemini"))
    app.state.db.transaction.side_effect = psycopg.OperationalError("private details")
    for db in [app.state.db, None]:
        app.state.db = db
        res = client.post("/orders/parse", data={"text": "x"})
        assert res.status_code == 503 and "private" not in res.text
        assert res.json()["error"]["code"] == "DATABASE_UNAVAILABLE"


def test_redis_failure_blocks_private_routes(client, stub_limits, monkeypatch):
    stub_limits.consume.side_effect = RedisConnectionError("private credentials")
    monkeypatch.setattr(orders, "parse_order", lambda *a: pytest.fail("Unexpected Gemini"))
    for result in [client.post("/orders/parse", data={"text": "x"}), client.get("/v1/me")]:
        assert result.status_code == 503 and "private" not in result.text
        assert result.json()["error"]["code"] == "RATE_LIMIT_UNAVAILABLE"
    app.state.db.transaction.assert_not_called()
    assert client.get("/health").status_code == 200


def test_quota_before_body(client, stub_limits, monkeypatch):
    stub_limits.consume.return_value = 21
    monkeypatch.setattr(uploads._LimitedRequest, "form", lambda *a, **kw: pytest.fail("Unexpected form"))
    res = client.post("/orders/parse", data={"text": "test"})
    assert res.status_code == 429 and res.headers["retry-after"] == "21"
    assert res.json()["error"]["retryable"] is True
    app.state.db.transaction.assert_not_called()


def test_file_and_stream_limits(client, monkeypatch):
    monkeypatch.setattr(orders, "parse_order", lambda *a: pytest.fail("Unexpected Gemini"))
    photo = b"x" * (MAX_IMAGE_BYTES + 1)
    assert client.post("/orders/parse", files={"photo": ("nota.jpg", photo)}).status_code == 413
    assert client.post("/orders/parse", headers={"content-length": str(uploads._MAX_BODY + 1)}).status_code == 413
    chunks = iter([b"--demo\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"x.jpg\"\r\n\r\n",
                   photo, b"x" * 65536, b"\r\n--demo--\r\n"])
    res = client.post("/orders/parse", content=chunks,
                      headers={"content-type": "multipart/form-data; boundary=demo"})
    assert res.status_code == 413


def test_openapi_parse_contract(client):
    spec = client.get("/openapi.json").json()["paths"]["/orders/parse"]["post"]
    assert spec["security"] == [{"HTTPBearer": []}]
    schema = spec["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert set(schema["properties"]) == {"text", "photo"}
