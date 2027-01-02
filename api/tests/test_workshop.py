"""Kontrak HTTP dan validasi tanpa server eksternal."""
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.main import app

OFFER = dict(name="Pemasok A", fabric_type="katun", width_cm=180, price_per_m=45000)
PATH = "/v1/suppliers"
CURRENT = "/v1/workshops/current"
ITEM = f"{PATH}/{uuid4()}"


@pytest.fixture
def client(signing, stub_limits):
    with TestClient(app) as client:
        app.state.db = Mock()
        app.state.db.transaction.side_effect = AssertionError("Checkout tidak diharapkan")
        client.headers["Authorization"] = "Bearer " + signing.sign(uuid4())
        client.headers["Idempotency-Key"] = str(uuid4())
        yield client


@pytest.mark.parametrize("changes", [
    {"name": "   "}, {"name": "x\x00"}, {"fabric_type": " "}, {"width_cm": 49.99},
    {"width_cm": 321}, {"width_cm": "180"}, {"price_per_m": 0}, {"price_per_m": -1},
    {"price_per_m": 2**63}, {"price_per_m": True}, {"price_per_m": 12.1}, {"is_regular": 1},
    {"active": True}, {"destination_ref": "private-marker"}, {"workshop_id": str(uuid4())},
    {"version": 1}, {"id": str(uuid4())},
])
def test_reject_supplier_input(client, changes):
    result = client.post(PATH, json={**OFFER, **changes})
    assert result.status_code == 422
    assert result.json()["error"]["code"] == "INVALID_INPUT"
    assert "private-marker" not in result.text


@pytest.mark.parametrize("path,body", [
    (CURRENT, {"name": "Workshop"}), (CURRENT, {"expected_version": 1}),
    (CURRENT, {"expected_version": 1, "name": None}),
    (CURRENT, {"expected_version": 1, "max_layers": 0}),
    (CURRENT, {"expected_version": 1, "time_limit_s": 301}),
    (CURRENT, {"expected_version": 1, "buffer_pct": -1}),
    (CURRENT, {"expected_version": 1, "spacing_mm": 3}),
    (ITEM, {"expected_version": 1, "active": None}),
    (ITEM, {"expected_version": 1, "destination_ref": "mock"}),
    (ITEM, {"expected_version": 1, "workshop_id": str(uuid4())}),
    (ITEM, {"expected_version": False, "is_regular": True}),
    (ITEM, {"expected_version": 0, "price_per_m": 45}),
])
def test_invalid_patch(client, path, body):
    assert client.patch(path, json=body).status_code == 422


@pytest.mark.parametrize("keys", [[], ["bad"], ["0"*32], [str(uuid4()), str(uuid4())]])
def test_single_idempotency_header_required(client, keys):
    del client.headers["Idempotency-Key"]
    r = client.post(PATH, json=OFFER, headers=[("Idempotency-Key", k) for k in keys])
    assert r.status_code == 422


@pytest.mark.parametrize("method,path,body", [
    ("GET", PATH, None), ("POST", PATH, OFFER),
    ("PATCH", ITEM, {"expected_version": 1, "active": False}),
    ("PATCH", CURRENT, {"expected_version": 1, "city": None}),
])
def test_private_routes_fail_closed(client, stub_limits, method, path, body):
    stub_limits.consume.return_value = 15
    r = client.request(method, path, json=body)
    assert r.status_code == 429 and r.headers["retry-after"] == "15"
    stub_limits.consume.side_effect = RedisConnectionError("private-marker")
    r = client.request(method, path, json=body)
    assert r.status_code == 503 and "private-marker" not in r.text
    stub_limits.consume.side_effect = None
    stub_limits.consume.return_value = 0
    del client.headers["Authorization"]
    assert client.request(method, path, json=body).status_code == 401


def test_size_and_response_contract(client):
    r = client.post(PATH, json={**OFFER, "name": "a"*17000})
    assert r.status_code == 413 and r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
    spec = client.get("/openapi.json").json()
    assert "destination_ref" not in spec["components"]["schemas"]["Supplier"]["properties"]
    assert spec["paths"][PATH]["post"]["security"] == [{"HTTPBearer": []}]
    assert spec["paths"][CURRENT]["patch"]["security"] == [{"HTTPBearer": []}]


def test_no_database_and_invalid_number(client):
    app.state.db = None
    for raw in ["NaN", "Infinity", "-Infinity"]:
        result = client.patch(CURRENT, content='{"expected_version":1,"buffer_pct":' + raw + '}',
                              headers={"Content-Type": "application/json"})
        assert result.status_code == 422 and raw not in result.text
    result = client.post(PATH, json=OFFER)
    assert result.status_code == 503 and result.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
