"""Uji agen dengan Gemini ASLI dari terminal. Kamu yang berperan sebagai pemilik.

Dari folder api:
    python -m scripts.cek_agen                  (butuh Redis dan worker nesting)
    python -m scripts.cek_agen --tanpa-worker   (panjang marker hanya perkiraan)
"""
import sys
import threading
import time

import uvicorn

from app.agent import runner
from app.config import settings
from app.db import approvals
from app.main import app
from app.tools import nesting_queue
from app.tools.plan_lays import set_areas_mm2

ORDER = {"customer_label": "Demo", "template_id": "kaos", "fabric_type": "Combed 30s", "fabric_width_cm": 180,
         "needed_by": "2027-02-15", "size_qty": {"S": 30, "M": 45, "L": 40, "XL": 10, "XXL": 0}}
PORT = 8765  # API sementara supaya webhook pemasok tiruan benar-benar lewat HTTP
PARAMS = {"price_per_m": None, "end_allowance_cm": 2, "buffer_pct": 3, "max_layers": 20,
          "max_marker_len_m": 10, "consumption_m_per_piece": 0.65}


def palsukan_worker() -> None:
    hasil = {}

    def run_nesting(lay_id, style, ratio, width_cm, table_m, time_limit_s=60, **_):
        areas = set_areas_mm2(style)
        hasil[lay_id] = sum(areas[s] * n for s, n in ratio.items()) / (width_cm * 10 * 0.8)
        return lay_id

    nesting_queue.run_nesting = run_nesting
    nesting_queue.get_nesting_result = lambda job: {"status": "done", "progress": 100, "marker": {
        "length_mm": round(hasil[job], 1), "efficiency_pct": 80.0, "fabric_width_mm": 1800, "placements": []}}


def tanya_marker(run: dict) -> tuple[str, bool, str | None]:
    gates = {o["id"]: o["approval"]["approval_id"] for o in run["options"] if o["approval"]}
    for o in run["options"]:
        if o["id"] in gates:
            star = "  <- rekomendasi" if o["target_id"] == run["recommended"] else ""
            print(f"  {o['id']}. {o['title']}: {o['cost']['fabric_m']} m, hemat {o['cost']['saved_m']} m, "
                  f"{len(o['lays'])} hamparan{star}")
    answer = input(f"Ketik {'/'.join(gates)} untuk menyetujui, atau tulis alasan menolak: ").strip()
    if answer.upper() in gates:
        return gates[answer.upper()], True, None
    best = next(o["id"] for o in run["options"] if o["target_id"] == run["recommended"])
    return gates[best], False, answer or "Kurang cocok"


def tanya_po(run: dict) -> tuple[str, bool, str | None]:
    po = run["purchase_order"]
    print("\n".join(f"  | {line}" for line in po["message"].splitlines()))
    answer = input("Ketik Y untuk mengirim, atau tulis alasan menolak: ").strip()
    yes = answer.upper() == "Y"
    return po["approval"]["approval_id"], yes, None if yes else answer or "Kurang cocok"


def main() -> int:
    if "--tanpa-worker" in sys.argv:
        palsukan_worker()
        print("Mode tanpa worker: angka di bawah PERKIRAAN, bukan hasil Sparrow.\n")
    settings.supplier_webhook_url = f"http://127.0.0.1:{PORT}/mock-supplier/orders"
    server = uvicorn.Server(uvicorn.Config(app, port=PORT, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()

    run_id, shown, asked = runner.start(ORDER, PARAMS), 0, None
    while True:
        time.sleep(1)
        run = runner.get_run(run_id)
        finished = [s for s in run["steps"] if s["status"] not in ("jalan", "menunggu")]
        for s in finished[shown:]:
            note = s["output"].get("detail") or s["output"].get("alasan") or ""
            print(f"[{s['status']}] {s['tool']} {s['input'] or ''} {note} ({s['duration_ms']} ms)")
        shown = len(finished)

        if run["status"] == "waiting_approval":
            waiting = [o["approval"]["approval_id"] for o in [*run["options"], run["purchase_order"] or {}]
                       if o.get("approval")]
            if asked == waiting:
                continue
            asked = waiting
            print(f"\n[{run['gate']}] Agen: {run['summary']}")
            approval_id, yes, note = (tanya_marker if run["gate"] == "G1" else tanya_po)(run)
            runner.decide(approval_id, yes, note, "terminal")
            print()
        elif run["status"] in ("done", "stopped", "failed"):
            print(f"\n{run['status']}: {run['message'] or run['error']}")
            if run["locked"]:
                lock = run["locked"]
                print("Tautan cetak:", ", ".join(p["pdf"] for p in lock["prints"]))
                reason = approvals.consume(lock["approval_id"], run_id, "marker", lock["target_id"], "x", "curang")
                print(f"Coba pakai persetujuan yang sama lagi -> server menolak: {reason}")
            if run["purchase_order"]:
                print(f"Pesanan kain: {run['purchase_order']['status']} {run['purchase_order']['supplier_ref'] or ''}")
            return 0 if run["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
