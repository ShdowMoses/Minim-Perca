import time

import pytest

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.tools.supplier_webhook import sign, signed_headers

client = TestClient(app)
BODY = b'{"id": "po-1", "meters": 79}'


@pytest.fixture(autouse=True)
def enable_local_mock(monkeypatch):
    monkeypatch.setattr(settings, "agent_local_demo", True)


def kirim(body, headers):
    return client.post("/mock-supplier/orders", content=body, headers=headers)


def test_kiriman_sah_dan_diulang():
    a, b = kirim(BODY, signed_headers(BODY, "po-1")), kirim(BODY, signed_headers(BODY, "po-1"))
    assert a.status_code == 200 and a.json() == b.json()


def test_kiriman_palsu_ditolak():
    sah, lama = signed_headers(BODY, "po-1"), str(int(time.time()) - 3600)
    assert kirim(BODY, {}).status_code == 401
    assert kirim(BODY, {**sah, "X-Signature": "0" * 64}).status_code == 401
    assert kirim(BODY.replace(b"79", b"790"), sah).status_code == 401  # isi diubah
    assert kirim(BODY, {**sah, "X-Timestamp": lama, "X-Signature": sign(BODY, lama)}).status_code == 401
    assert kirim(BODY, {**sah, "X-Timestamp": "besok"}).status_code == 401
    assert kirim(BODY, {**sah, "X-Timestamp": "9" * 5000}).status_code == 401
