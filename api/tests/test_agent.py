import json
import time

import pytest
from uuid import uuid4

from app.auth.dependencies import Owner
from langchain_core.messages import AIMessage
from sqlalchemy import select, text, update

from app.agent import graph, runner, tools
from app.db import approvals, purchasing
from app.tools import nesting_queue, purchase_order, supplier_webhook

TEST_OWNER = Owner(uuid4(), uuid4())
# Lacoste tidak ada di tabel pemasok, jadi agen selesai setelah marker terkunci.
ORDER = {"template_id": "kaos", "fabric_type": "Lacoste", "fabric_width_cm": 180,
         "needed_by": "2030-02-15", "size_qty": {"S": 30, "M": 45, "L": 40, "XL": 10}}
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
    kind = "po" if target.startswith("po-") else "marker"
    return [("request_approval", {"kind": kind, "target_id": target, "summary": "Paling hemat"})]


def jawaban(messages):
    return json.loads(messages[-1].content)


def kunci(messages):
    """LLM yang patuh: memakai approval_id dari jawaban request_approval."""
    j = jawaban(messages)
    return [("lock_marker", {"target_id": j["target_id"], "approval_id": j["approval_id"]}), "list_suppliers"]


def draf(nomor=0, **isi):
    return lambda m: [("draft_purchase_order", {"supplier_id": pemasok(m)[nomor]["supplier_id"], **isi})]


def pemasok(messages):
    return next(json.loads(m.content)["pemasok"] for m in reversed(messages) if m.type == "tool"
                and m.name == "list_suppliers")


def minta_po(messages):
    return minta(jawaban(messages)["po_id"])


def kirim(messages):
    j = jawaban(messages)
    return [("send_purchase_order", {"target_id": j["target_id"], "approval_id": j["approval_id"]})]


KIRIMAN = []


def webhook(body, headers):
    """Melewati endpoint pemasok tiruan yang asli, termasuk pemeriksaan tanda tangannya."""
    KIRIMAN.append((headers["Idempotency-Key"], json.loads(body)))
    r = client.post("/mock-supplier/orders", content=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def mulai_ulang():
    for f in (approvals._engine, graph.get_graph):
        f.cache_clear()
    runner._active.clear()
    runner._errors.clear()


@pytest.fixture(autouse=True)
def lingkungan(monkeypatch, tmp_path, owner_client):
    global client
    client = owner_client
    monkeypatch.setattr(approvals.settings, "agent_local_demo", True)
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
    monkeypatch.setattr(supplier_webhook, "post", webhook)
    KIRIMAN.clear()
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
    # Harga masukan pemilik diperlukan untuk kain tanpa pemasok langganan.
    r = client.post("/agent/runs", json={"order": {**ORDER, **order}, "params": {"price_per_m": 45000}})
    assert r.status_code == 202, r.text
    return r.json()["run_id"]


def putuskan(run, option_id, keputusan="approve", note=None):
    ap = next(o["approval"] for o in run["options"] if o["id"] == option_id)
    return client.post(f"/agent/approvals/{ap['approval_id']}/decision",
                       json={"decision": keputusan, "note": note})


def audit():
    with approvals.session() as s:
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
    assert [s["tool"] for s in run["steps"][-3:]] == ["request_approval", "lock_marker", "list_suppliers"]
    assert run["purchase_order"] is None and run["suppliers"] == []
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
    approvals.register_run("run1", TEST_OWNER)
    approvals.create_batch("run1", "b1", "marker", {"A": "h1", "B": "h2"}, "x")
    a, b = approvals.get_batch("b1")
    sah = (a.id, "run1", "marker", "A", "h1", "call-1")
    assert approvals.consume("palsu", *sah[1:]) == "NOT_FOUND"
    assert approvals.consume(*sah) == "NOT_APPROVED"
    approvals.decide(a.id, True, TEST_OWNER)
    assert approvals.consume(a.id, "run2", "marker", "A", "h1", "call-1") == "NOT_FOUND"
    assert approvals.consume(a.id, "run1", "po", "A", "h1", "call-1") == "WRONG_TARGET"
    assert approvals.consume(a.id, "run1", "marker", "B", "h1", "call-1") == "WRONG_TARGET"
    assert approvals.consume(b.id, "run1", "marker", "B", "h2", "call-1") == "NOT_APPROVED"  # opsi yang tidak dipilih
    assert approvals.consume(*sah) is None
    assert approvals.consume(*sah) is None  # panggilan yang sama diulang setelah koneksi putus
    assert approvals.consume(*sah[:-1], "call-2") == "ALREADY_USED"
    with pytest.raises(approvals.AlreadyDecided):
        approvals.decide(b.id, True, TEST_OWNER)
    assert [e for e, _ in audit()].count("APPROVAL_REQUIRED") == 7


def test_isi_berubah_membatalkan_persetujuan():
    approvals.register_run("run1", TEST_OWNER)
    approvals.create_batch("run1", "b1", "marker", {"A": "h1"}, "x")
    a = approvals.get_batch("b1")[0]
    approvals.decide(a.id, True, TEST_OWNER)
    assert approvals.consume(a.id, "run1", "marker", "A", "h-baru", "call-1") == "PAYLOAD_CHANGED"
    assert approvals.consume(a.id, "run1", "marker", "A", "h1", "call-1") == "NOT_APPROVED"  # tetap batal


def test_hash_peka_terhadap_isi():
    assert approvals.payload_hash({"a": 1, "b": [1, 2]}) == approvals.payload_hash({"b": [1, 2], "a": 1})
    assert approvals.payload_hash({"a": 1}) != approvals.payload_hash({"a": 1.1})


def test_lanjut_setelah_server_restart(monkeypatch):
    pakai(monkeypatch, SUSUN, minta("v1-A"), kunci, "ok")
    run = tunggu(mulai(), "waiting_approval")
    mulai_ulang()
    run = tunggu(run["run_id"], "waiting_approval")
    with monkeypatch.context() as m:
        m.setattr(runner, "_launch", lambda *_: None)
        assert putuskan(run, "A").status_code == 202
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


# ---------- cetak ----------

def test_cetak_hanya_setelah_dikunci(monkeypatch):
    pakai(monkeypatch, SUSUN, minta("v1-A"), kunci, "ok")
    run = tunggu(mulai(customer_label="Bu Rina"), "waiting_approval")
    marker_id = run["options"][0]["lays"][0]["marker"]["marker_id"]
    assert client.get(f"/print/{marker_id}.pdf").status_code == 404
    putuskan(run, "A")
    cetak = tunggu(run["run_id"], "done")["locked"]["prints"]
    assert len(cetak) == len(run["options"][0]["lays"])
    assert cetak[0]["title"].startswith("Bu Rina - Hamparan 1") and cetak[0]["pdf_sheets"]["A0"] >= 1
    pdf = client.get(cetak[0]["pdf"] + "?paper=A3")
    assert pdf.content.startswith(b"%PDF") and "bu-rina-hamparan-1" in pdf.headers["content-disposition"]
    gambar = [client.get(c["svg"]).text for c in cetak]
    assert gambar[0].startswith("<svg") and len(set(gambar)) == len(cetak)  # tiap hamparan punya tautan sendiri
    assert "POTONG" in client.get(cetak[0]["dxf"]).text
    assert client.get(cetak[0]["pdf"].replace(".pdf", ".exe")).status_code == 422


# ---------- pembelian (G2) ----------

def sampai_po(monkeypatch, *lanjutan, **order):
    """Jalankan sampai agen menunggu persetujuan PO."""
    llm = pakai(monkeypatch, SUSUN, minta("v1-A"), kunci, draf(), minta_po, *lanjutan)
    run = tunggu(mulai(**{"fabric_type": "Katun Combed 30 s navy", **order}), "waiting_approval")
    assert run["gate"] == "G1"
    putuskan(run, "A")
    return llm, tunggu_gerbang(run["run_id"], "G2")


def tunggu_gerbang(run_id, gate, po_lama=None):
    for _ in range(500):
        run = tunggu(run_id, "waiting_approval")
        if run["gate"] == gate and (run["purchase_order"] or {}).get("po_id") != po_lama:
            return run
        time.sleep(0.01)
    raise AssertionError("Gerbang tidak muncul")


def putuskan_po(run, keputusan="approve", note=None):
    return client.post(f"/agent/approvals/{run['purchase_order']['approval']['approval_id']}/decision",
                       json={"decision": keputusan, "note": note})


def test_po_dikirim_setelah_disetujui(monkeypatch):
    llm, run = sampai_po(monkeypatch, kirim, "Selesai.")
    po = run["purchase_order"]
    kebutuhan = float(run["options"][0]["cost"]["fabric_m"])
    assert kebutuhan <= po["meters"] < kebutuhan + 1 and po["total_rp"] == po["meters"] * 45000
    assert po["supplier_name"] == "Toko Kain Contoh A" and po["needed_by"] == "2030-02-01"
    assert po["status"] == "draft" and not KIRIMAN and len(run["suppliers"]) == 3
    putuskan_po(run)
    run = tunggu(run["run_id"], "done")
    assert run["purchase_order"]["status"] == "sent" and run["purchase_order"]["supplier_ref"].startswith("SO-")
    assert [k for k, _ in KIRIMAN] == [po["po_id"]] and KIRIMAN[0][1]["total_rp"] == po["total_rp"]
    assert [e for e, _ in audit()] == ["REQUESTED", "APPROVED", "EXECUTED"] * 2 and not llm.skenario


def test_po_ditolak_lalu_ganti_pemasok(monkeypatch):
    _, lama = sampai_po(monkeypatch, draf(1, meters=90), minta_po, kirim, "ok")
    putuskan_po(lama, "reject", "Harga terlalu mahal")
    baru = tunggu_gerbang(lama["run_id"], "G2", lama["purchase_order"]["po_id"])
    assert baru["purchase_order"]["price_per_m"] == 43500 and baru["purchase_order"]["meters"] == 90
    assert putuskan_po(lama).status_code == 409
    putuskan_po(baru)
    tunggu(lama["run_id"], "done")
    assert [k for k, _ in KIRIMAN] == [baru["purchase_order"]["po_id"]]


def test_pemilik_tidak_jadi_membeli(monkeypatch):
    _, run = sampai_po(monkeypatch, "Baik, tidak jadi dipesan.")
    putuskan_po(run, "reject", "Stok masih ada")
    run = tunggu(run["run_id"], "done")
    assert run["purchase_order"]["status"] == "rejected" and run["locked"] and not KIRIMAN


def test_llm_tidak_bisa_mengirim_po_tanpa_izin(monkeypatch):
    def nekat(messages):
        return [("send_purchase_order", {"target_id": jawaban(messages)["po_id"], "approval_id": "disetujui"})]

    pakai(monkeypatch, SUSUN, minta("v1-A"), kunci, draf(), nekat, "Terkirim!", "Terkirim!", "Terkirim!")
    run = tunggu(mulai(fabric_type="Combed 30s"), "waiting_approval")
    putuskan(run, "A")
    run = tunggu(run["run_id"], "done")
    assert run["steps"][-1]["output"]["error"] == "APPROVAL_REQUIRED"
    assert run["purchase_order"]["status"] == "draft" and not KIRIMAN


def test_po_diubah_setelah_disetujui_tidak_terkirim(monkeypatch):
    _, run = sampai_po(monkeypatch, kirim, "a", "b", "c")
    po = run["purchase_order"]
    with approvals.session() as s, s.begin():
        s.execute(update(purchasing.PurchaseOrder).where(purchasing.PurchaseOrder.id == po["po_id"])
                  .values(total_rp=1))
    putuskan_po(run)
    run = tunggu(run["run_id"], "done")
    assert run["steps"][-1]["output"]["alasan"] == "PAYLOAD_CHANGED" and not KIRIMAN


def test_pemasok_mati_lalu_dicoba_lagi(monkeypatch):
    percobaan = []

    def mati(body, headers):
        percobaan.append(headers["Idempotency-Key"])
        raise TimeoutError

    _, run = sampai_po(monkeypatch, kirim, "ok")
    monkeypatch.setattr(supplier_webhook, "post", mati)
    putuskan_po(run)
    gagal = tunggu(run["run_id"], "failed")
    assert "Pemasok tidak merespons" in gagal["error"] and len(percobaan) == 3  # 1 + 2 ulangan
    monkeypatch.setattr(supplier_webhook, "post", webhook)
    client.post(f"/agent/runs/{run['run_id']}/retry")
    assert tunggu(run["run_id"], "done")["purchase_order"]["status"] == "sent"
    assert set(percobaan) == {KIRIMAN[0][0]} and len(KIRIMAN) == 1


def test_database_lama_tetap_bisa_dipakai():
    """Tabel approvals dari PR #20 belum punya kolom consumed_call."""
    with approvals.session() as s, s.begin():
        s.execute(text("ALTER TABLE approvals DROP COLUMN consumed_call"))
    mulai_ulang()
    approvals.create_batch("run1", "b1", "marker", {"A": "h1"}, "x")
    assert approvals.get_batch("b1")[0].consumed_call is None


@pytest.mark.parametrize("kain, lebar, jumlah", [
    ("combed 30s", 180, 3), ("Cotton Combed 30 S hitam", 150, 3), ("drill navy", 150, 3),
    ("Katun", 150, 0), ("Combed", 150, 0), ("Combed 30s", 170, 0), ("Denim", 150, 0)])
def test_mencari_pemasok(kain, lebar, jumlah):
    rows = purchasing.find_suppliers(kain, lebar)
    assert len(rows) == jumlah and (not rows or rows[0]["is_regular"])


@pytest.mark.parametrize("ubah", [
    {"supplier_id": "sup-karangan"}, {"meters": 0}, {"meters": 99999},
    {"needed_by": "2030-02-16"}, {"needed_by": "2027-01-01"}])
def test_draf_po_ditolak(ubah):
    from datetime import date
    isi = {"supplier_id": "sup-a-combed30s-180", "meters": None, "needed_by": None, **ubah}
    if isi["needed_by"]:
        isi["needed_by"] = date.fromisoformat(isi["needed_by"])
    with pytest.raises(ValueError):
        purchase_order.draft_purchase_order("run1", {**ORDER, "fabric_type": "Combed 30s"}, "78.05",
                                            **isi, today=date(2027, 1, 2))


def test_harga_rencana_ikut_pemasok_langganan(monkeypatch):
    pakai(monkeypatch, SUSUN, minta("v1-A"))
    assert tunggu(mulai(fabric_type="Katun drill"), "waiting_approval")["params"]["price_per_m"] == 42000


def test_owner_and_workshop_checked_for_every_action(monkeypatch, signing):
    pakai(monkeypatch, SUSUN, minta("v1-A"), kunci, "ok")
    run_id = mulai()
    run = tunggu(run_id, "waiting_approval")
    approval_id = run["options"][0]["approval"]["approval_id"]
    marker_id = run["options"][0]["lays"][0]["marker"]["marker_id"]
    db = client.app.state.db
    profile = db.cursor.fetchone.return_value
    auth = client.headers["Authorization"]
    for other in ("user", "workshop", "inactive"):
        client.headers["Authorization"] = "Bearer " + signing.sign(uuid4()) if other == "user" else auth
        db.cursor.fetchone.return_value = {"user": profile, "workshop": ("owner", uuid4()), "inactive": None}[other]
        denied = 403 if other == "inactive" else 404
        assert client.get(f"/agent/runs/{run_id}").status_code == denied
        assert client.get(f"/agent/runs/{run_id}/markers/{marker_id}").status_code == denied
        assert client.post(f"/agent/runs/{run_id}/retry").status_code == denied
        assert putuskan(run, "A").status_code == denied
    db.cursor.fetchone.return_value = profile
    assert putuskan(run, "A").status_code == 202
    assert tunggu(run_id, "done")["locked"]
    with approvals.session() as s:
        binding = s.get(approvals.RunOwner, run_id)
        assert binding.workshop == str(profile[1])
        assert s.get(approvals.Approval, approval_id).decided_by == binding.subject


def test_no_silent_price_or_total_fallback(monkeypatch):
    pakai(monkeypatch)
    r = client.post("/agent/runs", json={"order": ORDER})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PRICE_REQUIRED"
    r = client.post("/agent/runs", json={"order": {**ORDER, "stated_total": 124}})
    assert r.status_code == 409 and r.json()["error"]["code"] == "TOTAL_CONFIRM_REQUIRED"
    with approvals.session() as s:
        assert s.scalar(select(approvals.RunOwner)) is None
