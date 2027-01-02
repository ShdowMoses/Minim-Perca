"""Validasi kontrak sebelum checkout koneksi, tanpa jaringan."""
from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.production import PatternUnavailable, _prepare
from app.auth.dependencies import ApiError
from app.db.orders import _state
from app.main import app
from app.schemas.production import OrderInput
from app.tools.plan_lays import PlanError

PATH = "/v1/orders"
ITEM = f"{PATH}/{uuid4()}"
TODAY = date(2027, 1, 2)


@pytest.fixture
def client(signing, stub_limits):
    with TestClient(app) as c:
        app.state.db = Mock()
        app.state.db.transaction.side_effect = AssertionError("Tidak boleh checkout")
        c.headers.update({"Authorization": "Bearer " + signing.sign(uuid4()),
                          "Idempotency-Key": str(uuid4())})
        yield c


@pytest.mark.parametrize("bad", [
    {}, {"size_qty": {"M": -1}}, {"size_qty": {"M": True}}, {"size_qty": {"S": 5000, "XL": 1}},
    {"size_qty": {"3XL": 1}}, {"size_qty": {"L": 1.1}}, {"size_qty": {"M": "2"}},
    {"size_qty": None}, {"stated_total": -1}, {"template_id": "jas"}, {"fabric_type": "  "},
    {"fabric_width_cm": 49.9}, {"fabric_width_cm": 321}, {"needed_by": 0},
    {"needed_by": "2027-02-29"}, {"confirm_total": 1}, {"stated_total": True},
    {"goal": "x\x00"}, {"customer_label": "x" * 201}, {"warnings": ["untrusted"]},
    {"workshop_id": str(uuid4())}, {"status": "ready"}, {"confirmed_total_version": 1},
    {"source_path": "untrusted"}, {"missing_fields": []}, {"cost": 1},
])
def test_invalid_order(client, bad):
    result = client.post(PATH, json=bad)
    assert result.status_code == 422
    assert "untrusted" not in result.text


@pytest.mark.parametrize("method,path,body", [
    ("PATCH", ITEM, {"expected_version": 1}),
    ("PATCH", ITEM, {"size_qty": {"M": 1}}),
    ("PATCH", ITEM, {"expected_version": True, "goal": "test"}),
    ("POST", ITEM + "/runs", {"expected_version": 1, "max_options": 4}),
    ("POST", ITEM + "/runs", {"expected_version": 1, "max_options": 0}),
    ("POST", ITEM + "/runs", {"expected_version": 1, "reason_code": "retry"}),
    ("POST", ITEM + "/runs", {"expected_version": 1, "price_per_m": 0}),
    ("POST", ITEM + "/runs", {"expected_version": 1, "orchestrator": "llm"}),
    ("GET", PATH + "?limit=101", None), ("GET", PATH + "?status=free", None)
])
def test_invalid_action(client, method, path, body):
    assert client.request(method, path, json=body).status_code == 422


def test_key_auth_and_size(client):
    assert client.post(PATH, json={"goal": "a"*17000}).status_code == 413
    del client.headers["Idempotency-Key"]
    for headers in [[], [("Idempotency-Key", str(uuid4()))]*2, [("Idempotency-Key", "0"*32)]]:
        assert client.post(PATH, headers=headers, json={"template_id": "rok"}).status_code == 422
    del client.headers["Authorization"]
    assert client.get(PATH).status_code == 401
    assert client.get(f"/v1/runs/{uuid4()}").status_code == 401


def test_deadline_confirmation_and_limits():
    data = dict(template_id="kaos", size_qty={"S": 5000}, fabric_type="cotton",
                fabric_width_cm=50, needed_by=TODAY)
    assert _state(OrderInput(**data), TODAY) == "ready"
    assert _state(OrderInput(**data, stated_total=1), TODAY) == "draft"
    assert _state(OrderInput(**data, stated_total=1, confirm_total=True), TODAY) == "ready"
    for fields, code in [({"confirm_total": True}, "INVALID_CONFIRMATION"),
                         ({"needed_by": "2027-01-01"}, "INVALID_DEADLINE")]:
        with pytest.raises(ApiError) as exc:
            _state(OrderInput(**{**data, **fields}), TODAY)
        assert exc.value.code == code
    with pytest.raises(ApiError, match="Masukkan"):
        _state(OrderInput(goal="Produksi"), TODAY)


@pytest.mark.parametrize("style", ["kaos", "kemeja", "rok"])
def test_snapshot_planning(style):
    qty = {"S": 30, "M": 45, "L": 40, "XL": 10, "XXL": 3}
    snapshot = dict(template_id=style, size_qty=qty, revision="1", source_ref=f"api/app/patterns/{style}",
                    fabric_width_cm=180, max_marker_len_m=10, max_layers=20,
                    edge_margin_mm=10, seam_allowance_cm=1)
    plans = _prepare(snapshot, 3)
    assert 1 <= len(plans) <= 3
    for _, jobs in plans:
        for size, total in qty.items():
            assert sum(lay.layers * lay.ratio.get(size, 0) for lay, _ in jobs) == total
        assert all(pieces and lay.layers <= 20 and 0 < lay.est_marker_length_m <= 10
                   for lay, pieces in jobs)
    with pytest.raises(PatternUnavailable):
        _prepare({**snapshot, "revision": "unknown"}, 3)
    with pytest.raises(PlanError):
        _prepare({**snapshot, "max_marker_len_m": 0.1}, 3)
