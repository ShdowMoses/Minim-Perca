import tasks
from nesting import NestingError, NestingRequest, verify

PAYLOAD = {
    "job_id": "uji-1", "fabric_width_mm": 1500, "max_marker_length_mm": 6000, "time_limit_s": 3,
    "pieces": [{"piece_id": "M-depan", "points": [(0, 0), (700, 0), (700, 500), (0, 500)],
                "quantity": 1}],
}


def jalankan(monkeypatch, fake, payload=PAYLOAD):
    monkeypatch.setattr(tasks.nest, "update_state", lambda **kw: None)
    monkeypatch.setattr(tasks, "run_nesting", fake)
    return tasks.nest.apply(args=[payload]).get()


def gagal_dengan(code, calls):
    def fake(req, binary):
        calls.append(1)
        raise NestingError(code)
    return fake


def test_timeout_dicoba_ulang_dua_kali(monkeypatch):
    calls = []
    assert jalankan(monkeypatch, gagal_dengan("TIMEOUT", calls))["error"] == "TIMEOUT"
    assert len(calls) == 3


def test_marker_terlalu_panjang_tidak_diulang(monkeypatch):
    calls = []
    assert jalankan(monkeypatch, gagal_dengan("MARKER_TOO_LONG", calls))["error"] == "MARKER_TOO_LONG"
    assert len(calls) == 1


def test_masukan_salah(monkeypatch):
    out = jalankan(monkeypatch, None, {**PAYLOAD, "pieces": []})
    assert out["error"] == "INVALID_REQUEST"


def test_efisiensi_br05():
    # 700 x 500 mm pada lebar 1500 mm dan panjang 1000 mm = 23,33%
    solution = {"strip_width": 1000, "layout": {"placed_items": [
        {"item_id": 0, "transformation": {"rotation": 0, "translation": [0, 0]}}]}}
    assert verify(NestingRequest(**PAYLOAD), solution)["efficiency_pct"] == 23.33