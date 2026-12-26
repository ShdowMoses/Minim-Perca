import time
from types import SimpleNamespace

import pytest

from app.tools import nesting_queue as nq


@pytest.fixture
def antrean(monkeypatch):
    sent = []
    monkeypatch.setattr(nq.celery_app.backend, "store_result", lambda *a, **k: None)
    monkeypatch.setattr(nq.celery_app, "send_task", lambda name, **kw: sent.append((name, kw)))
    return sent


def hasil(monkeypatch, state, info=None):
    fake = SimpleNamespace(state=state, info=info)
    monkeypatch.setattr(nq.celery_app, "AsyncResult", lambda job_id: fake)
    return nq.get_nesting_result("x")


def test_job_diantrekan(antrean):
    job_id = nq.run_nesting("lay1", "kaos", {"M": 2, "L": 0}, 180, 10)
    name, kw = antrean[0]
    payload = kw["args"][0]
    assert name == "nesting.run" and kw["task_id"] == job_id == payload["job_id"]
    assert payload["fabric_width_mm"] == 1800
    assert all(p["piece_id"].startswith("M-") for p in payload["pieces"])


@pytest.mark.parametrize("kw", [
    {"rotations": (0, 90)}, {"fabric_width_cm": 40}, {"time_limit_s": 301},
    {"ratio": {"M": 0}}, {"lay_id": "../x"},
    {"ratio": {"S": 1, "M": -3}}, {"ratio": {"XXL": 1}, "fabric_width_cm": 50},
])
def test_masukan_ditolak(antrean, kw):
    args = dict(lay_id="lay1", style="kaos", ratio={"M": 1},
                fabric_width_cm=180, max_marker_len_m=10)
    with pytest.raises(ValueError):
        nq.run_nesting(**{**args, **kw})
    assert not antrean


def test_status(monkeypatch):
    assert hasil(monkeypatch, "PENDING")["status"] == "not_found"
    assert hasil(monkeypatch, "QUEUED")["status"] == "queued"
    run = hasil(monkeypatch, "STARTED", {"started_at": time.time() - 30, "time_limit_s": 60})
    assert run["status"] == "running" and 45 <= run["progress"] <= 55
    gagal = hasil(monkeypatch, "SUCCESS", {"status": "failed", "error": "TIMEOUT"})
    assert gagal["error"] == "TIMEOUT"


def test_selesai_menyertakan_svg(monkeypatch):
    marker = {"length_mm": 100.0, "fabric_width_mm": 1500.0, "efficiency_pct": 1.0,
            "placements": [{"piece_id": "a", "rotation": 0, "points": [[0, 0], [1, 0], [1, 1]]}]}
    out = hasil(monkeypatch, "SUCCESS", {"status": "done", "marker": marker})
    assert out["progress"] == 100 and "<polygon" in out["marker"]["svg"]