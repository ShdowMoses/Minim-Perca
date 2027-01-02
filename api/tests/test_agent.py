import time

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.agent import graph, runner, tools
from app.db import approvals
from app.main import app
from app.tools import nesting_queue

client = TestClient(app)
ORDER = {"template_id": "kaos", "fabric_type": "Combed 30s", "fabric_width_cm": 180,
         "needed_by": "2027-02-15", "size_qty": {"S": 30, "M": 45, "L": 40, "XL": 10}}
SUSUN = ["plan_lays", "run_nesting", "get_nesting_result", "calc_fabric_cost"]


class LLMTiruan:
    """Menjalankan skenario. Isi skenario: daftar panggilan, teks, Exception, atau fungsi(pesan)."""

    def __init__(self, *skenario):
        self.skenario, self.n = list(skenario), 0

    def invoke(self, messages):
        isi = self.skenario.pop(0)
        if callable(isi):
            isi = isi(messages)
        if isinstance(isi, Exception):
            raise isi
        if isinstance(isi, str):
            return AIMessage(isi)
        calls = []
        for c in isi:
            name, args = c if isinstance(c, tuple) else (c, {})
            self.n += 1
            calls.append({"name": name, "args": args, "id": f"c{self.n}"})
        return AIMessage("", tool_calls=calls)


def minta(target):
    return [("request_approval", {"target_id": target, "summary": "Paling hemat"})]


def kunci(messages):
    """LLM yang patuh: memakai approval_id dari jawaban request_approval."""
    import json
    jawab = json.loads(messages[-1].content)
    return [("lock_marker", {"target_id": jawab["target_id"], "approval_id": jawab["approval_id"]})]


def mulai_ulang():
    for f in (approvals._engine, graph.get_graph):
        f.cache_clear()
    runner._active.clear()
    runner._errors.clear()


@pytest.fixture(autouse=True)
def lingkungan(monkeypatch, tmp_path):
    monkeypatch.setattr(approvals.settings, "agent_database_url", "")
    monkeypatch.setattr(approvals, "SQLITE_FILE", tmp_path / "agent.db")
    monkeypatch.setattr(tools, "POLL_S", 0.01)
    antrean = {}

    def run_nesting(lay_id, style, ratio, width, table, **kw):
        job = f"{lay_id}-job"
        antrean[job] = 600.0 * sum(ratio.values())
        return job

    def hasil(job):
        return {"status": "done", "progress": 100, "marker": {
            "length_mm": antrean[job], "efficiency_pct": 80.0, "fabric_width_mm": 1800, "svg": "<svg/>",
            "placements": [{"piece_id": "M-depan", "rotation": 0, "points": [[0, 0], [1, 0], [1, 1]]}]}}

    monkeypatch.setattr(nesting_queue, "run_nesting", run_nesting)
    monkeypatch.setattr(nesting_queue, "get_nesting_result", hasil)
    mulai_ulang()
    yield
    mulai_ulang()


def pakai(monkeypatch, *skenario):
    llm = LLMTiruan(*skenario)
    monkeypatch.setattr(graph, "get_llm", lambda: llm)
    monkeypatch.setattr(runner, "get_llm", lambda: llm)
    return llm


def tunggu(run_id, *status):
    for _ in range(500):
        r = client.get(f"/agent/runs/{run_id}").json()
        if r["status"] in status:
            return r
        time.sleep(0.01)
    raise AssertionError(f"Berhenti di {r['status']}: {r['steps'][-1:]} {r['error']}")


def mulai(**order):
    r = client.post("/agent/runs", json={"order": {**ORDER, **order}})
    assert r.status_code == 202, r.text
    return r.json()["run_id"]


def putuskan(run, option_id, keputusan="approve", note=None):
    ap = next(o["approval"] for o in run["options"] if o["id"] == option_id)
    return client.post(f"/agent/approvals/{ap['approval_id']}/decision",
                       json={"decision": keputusan, "note": note})


def audit():
    with approvals._session() as s:
        return [(a.event, a.detail) for a in s.scalars(select(approvals.AuditLog).order_by(approvals.AuditLog.id))]


def test_berhenti_di_gerbang_lalu_terkunci(monkeypatch):
    pakai(monkeypatch, ["get_pattern_set", *SUSUN], minta("v1-A"), kunci, "Marker terkunci.")
    run_id = mulai()
    run = tunggu(run_id, "waiting_approval")
    assert run["locked"] is None and run["recommended"] == "v1-A"
    assert run["steps"][-1]["tool"] == "request_approval" and run["steps"][-1]["status"] == "menunggu"
    a = run["options"][0]
    assert a["cost"]["baseline_m"] == "81.25" and a["lays"][0]["marker"]["length_mm"] > 0
    assert len(a["approval"]["payload_hash"]) == 64

    assert putuskan(run, "A").status_code == 202
    assert putuskan(run, "A").status_code == 409  # klik kedua
    run = tunggu(run_id, "done")
    assert run["locked"]["target_id"] == "v1-A" and run["message"] == "Marker terkunci."
    assert [s["status"] for s in run["steps"][-2:]] == ["disetujui", "selesai"]
    assert [e for e, _ in audit()] == ["REQUESTED", "APPROVED", "EXECUTED"]
    marker = client.get(f"/agent/runs/{run_id}/markers/{run['locked']['marker_ids'][0]}").json()
    assert marker["placements"] and "svg" not in marker


def test_pemilik_memilih_opsi_lain(monkeypatch):
    pakai(monkeypatch, SUSUN, minta("v1-A"), kunci, "ok")
    run = tunggu(mulai(), "waiting_approval")
    putuskan(run, "B")
    assert tunggu(run["run_id"], "done")["locked"]["target_id"] == "v1-B"


def test_ditolak_lalu_disusun_ulang(monkeypatch):
    llm = pakai(monkeypatch, SUSUN, minta("v1-A"),
                [("plan_lays", {"max_marker_len_m": 4}), *SUSUN[1:]], minta("v2-A"), kunci, "ok")
    lama = tunggu(mulai(), "waiting_approval")
    assert putuskan(lama, "A", "reject").status_code == 422  # alasan wajib
    putuskan(lama, "A", "reject", "Marker terlalu panjang")
    for _ in range(500):
        baru = tunggu(lama["run_id"], "waiting_approval")
        if baru["recommended"] == "v2-A":
            break
        time.sleep(0.01)
    assert putuskan(lama, "B").status_code == 409  # persetujuan rencana lama tidak berlaku
    putuskan(baru, "A")
    assert tunggu(lama["run_id"], "done")["locked"]["target_id"] == "v2-A"
    assert not llm.skenario


@pytest.mark.parametrize("args", [
    {"target_id": "v1-A", "approval_id": "disetujui-pemilik"}, {"target_id": "v1-A"}])
def test_llm_tidak_bisa_melewati_gerbang(monkeypatch, args):
    pakai(monkeypatch, SUSUN, [("lock_marker", args)], "Sudah dikunci!", "Sudah!", "Sudah!")
    run = tunggu(mulai(), "stopped")
    assert run["locked"] is None
    assert run["steps"][-1]["output"]["error"] in ("APPROVAL_REQUIRED", "ARGUMEN_SALAH")


def test_penjaga_menolak_persetujuan_tidak_sah():
    approvals.create_batch("run1", "b1", "marker", {"A": "h1", "B": "h2"}, "x")
    a, b = approvals.get_batch("b1")
    sah = (a.id, "run1", "marker", "A", "h1")
    assert approvals.consume("palsu", *sah[1:]) == "NOT_FOUND"
    assert approvals.consume(*sah) == "NOT_APPROVED"
    approvals.decide(a.id, True, "pemilik")
    assert approvals.consume(a.id, "run2", "marker", "A", "h1") == "WRONG_TARGET"
    assert approvals.consume(a.id, "run1", "po", "A", "h1") == "WRONG_TARGET"
    assert approvals.consume(a.id, "run1", "marker", "B", "h1") == "WRONG_TARGET"
    assert approvals.consume(b.id, "run1", "marker", "B", "h2") == "NOT_APPROVED"  # opsi yang tidak dipilih
    assert approvals.consume(*sah) is None
    assert approvals.consume(*sah) == "ALREADY_USED"
    with pytest.raises(approvals.AlreadyDecided):
        approvals.decide(b.id, True, "pemilik")
    assert [e for e, _ in audit()].count("APPROVAL_REQUIRED") == 7


def test_isi_berubah_membatalkan_persetujuan():
    approvals.create_batch("run1", "b1", "marker", {"A": "h1"}, "x")
    a = approvals.get_batch("b1")[0]
    approvals.decide(a.id, True, "pemilik")
    assert approvals.consume(a.id, "run1", "marker", "A", "h-baru") == "PAYLOAD_CHANGED"
    assert approvals.consume(a.id, "run1", "marker", "A", "h1") == "NOT_APPROVED"  # tetap batal


def test_hash_peka_terhadap_isi():
    assert approvals.payload_hash({"a": 1, "b": [1, 2]}) == approvals.payload_hash({"b": [1, 2], "a": 1})
    assert approvals.payload_hash({"a": 1}) != approvals.payload_hash({"a": 1.1})


def test_lanjut_setelah_server_restart(monkeypatch):
    pakai(monkeypatch, SUSUN, minta("v1-A"), kunci, "ok")
    run = tunggu(mulai(), "waiting_approval")
    mulai_ulang()
    run = tunggu(run["run_id"], "waiting_approval")
    approvals.decide(run["options"][0]["approval"]["approval_id"], True, "pemilik")
    mulai_ulang()  # server mati tepat setelah tombol ditekan
    assert tunggu(run["run_id"], "done")["locked"]


def test_gagal_lalu_dicoba_lagi(monkeypatch):
    pakai(monkeypatch, SUSUN, Exception("429 RESOURCE_EXHAUSTED"), minta("v1-A"))
    run = tunggu(mulai(), "failed")
    assert "Kuota Gemini" in run["error"] and len(run["steps"]) == 4
    client.post(f"/agent/runs/{run['run_id']}/retry")
    assert tunggu(run["run_id"], "waiting_approval")["error"] is None


def test_batas_pemilik_tidak_bisa_dilampaui_llm(monkeypatch):
    dipakai = {}
    asli = tools.plan_lays

    def catat(style, qty, width, layers, table, eff):
        dipakai.update(layers=layers, table=table)
        return asli(style, qty, width, layers, table, eff)

    monkeypatch.setattr(tools, "plan_lays", catat)
    pakai(monkeypatch, [("plan_lays", {"max_layers": 500, "max_marker_len_m": 99})], "a", "b", "c")
    tunggu(mulai(), "stopped")
    assert dipakai == {"layers": 20, "table": 10}


def test_worker_mati(monkeypatch):
    monkeypatch.setattr(tools, "STALL_S", 0.05)
    monkeypatch.setattr(nesting_queue, "get_nesting_result", lambda j: {"status": "queued", "progress": 0})
    pakai(monkeypatch, SUSUN)
    assert "Worker nesting" in tunggu(mulai(), "failed")["error"]


def test_opsi_gagal_nesting_tidak_ditawarkan(monkeypatch):
    asli = nesting_queue.get_nesting_result
    monkeypatch.setattr(nesting_queue, "get_nesting_result", lambda j: (
        {"status": "failed", "progress": 0, "error": "MARKER_TOO_LONG"} if j.startswith("v1-1") else asli(j)))
    pakai(monkeypatch, SUSUN, minta("v1-A"), minta("v1-B"))
    run = tunggu(mulai(), "waiting_approval")
    assert run["options"][0]["error"] == "MARKER_TOO_LONG" and run["options"][0]["approval"] is None
    assert run["recommended"] == "v1-B"


def test_masukan_ditolak(monkeypatch):
    pakai(monkeypatch)
    r = client.post("/agent/runs", json={"order": {**ORDER, "fabric_width_cm": None}})
    assert r.status_code == 422 and "fabric_width_cm" in r.text
    assert client.get("/agent/runs/tidak-ada").status_code == 404
    assert client.post("/agent/approvals/x/decision", json={"decision": "approve"}).status_code == 404


def test_tanpa_kunci_gemini(monkeypatch):
    monkeypatch.setattr(graph.settings, "gemini_api_key", "")
    graph.get_llm.cache_clear()
    assert client.post("/agent/runs", json={"order": ORDER}).status_code == 503
