import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import offcuts
from app.tools.classify_offcut import UNSURE, ClassifyError, classify_offcut

JPG = b"\xff\xd8\xff" + b"0" * 20
BAIK = {"is_fabric": True, "material": "Katun drill", "color": " Navy ", "size_class": "sedang", "confidence": 0.9}


def gemini(jawaban):
    text = jawaban if isinstance(jawaban, str) else json.dumps(jawaban)
    return SimpleNamespace(models=SimpleNamespace(generate_content=lambda **k: SimpleNamespace(text=text)))


def test_hasil_bisa_langsung_dipakai_form():
    hasil = classify_offcut(JPG, 6.5, client=gemini(BAIK))
    assert hasil.model_dump() == {"material": "Katun drill", "color": "Navy", "size_class": "sedang",
                                  "weight_kg": 6.5, "ai_confidence": 0.9}


def test_yang_tidak_terbaca_tetap_kosong():
    hasil = classify_offcut(JPG, client=gemini({**BAIK, "material": None, "color": None}))
    assert hasil.material is None and hasil.color is None and hasil.ai_confidence == UNSURE
    assert classify_offcut(JPG, client=gemini({**BAIK, "confidence": 95})).ai_confidence == 1


def test_bukan_kain():
    with pytest.raises(ValueError, match="potongan kain"):
        classify_offcut(JPG, client=gemini({**BAIK, "is_fabric": False}))


@pytest.mark.parametrize("jawaban", ["", "bukan json", {**BAIK, "material": "Sutra"}])
def test_jawaban_rusak(jawaban):
    with pytest.raises(ClassifyError):
        classify_offcut(JPG, client=gemini(jawaban))


def test_endpoint(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(offcuts, "classify_offcut",
                        lambda image, weight: classify_offcut(image, weight, client=gemini(BAIK)))
    r = client.post("/offcuts/classify", files={"photo": ("p.jpg", JPG)}, data={"weight_kg": "3"})
    assert r.status_code == 200 and r.json()["weight_kg"] == 3
    assert client.post("/offcuts/classify", files={"photo": ("p.gif", b"GIF89a")}).status_code == 400
    assert client.post("/offcuts/classify", files={"photo": ("p.jpg", JPG)}, data={"weight_kg": "0"}).status_code == 422
    assert client.post("/offcuts/classify").status_code == 422
