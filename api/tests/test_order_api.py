from fastapi.testclient import TestClient

from app.main import app
from app.routers import orders
from app.schemas.order import OrderDraft
from app.tools.parse_order import ParseOrderError

client = TestClient(app)


def test_text_and_photo_reach_parse_order(monkeypatch):
    received = []

    def fake(text, image):
        received.append((text, image))
        return OrderDraft(fabric_type="Combed 30s")

    monkeypatch.setattr(orders, "parse_order", fake)
    res = client.post("/orders/parse", data={"text": "kaos 10"}, files={"photo": ("nota.jpg", b"isi foto")})
    assert res.status_code == 200
    assert res.json()["fabric_type"] == "Combed 30s"
    assert received == [("kaos 10", b"isi foto")]


def test_empty_order_is_400():
    assert client.post("/orders/parse").status_code == 400


def test_gemini_failure_is_502(monkeypatch):
    def fail(text, image):
        raise ParseOrderError("coba lagi")

    monkeypatch.setattr(orders, "parse_order", fail)
    assert client.post("/orders/parse", data={"text": "x"}).status_code == 502