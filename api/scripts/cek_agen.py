"""Uji agen dengan Gemini ASLI dari terminal. Kamu yang berperan sebagai pemilik.

Dari folder api:
    python -m scripts.cek_agen                  (butuh Redis dan worker nesting)
    python -m scripts.cek_agen --tanpa-worker   (panjang marker hanya perkiraan)
"""
import sys
import time

from app.agent import runner
from app.db import approvals
from app.tools import nesting_queue
from app.tools.plan_lays import set_areas_mm2

ORDER = {"customer_label": "Demo", "template_id": "kaos", "fabric_type": "Combed 30s", "fabric_width_cm": 180,
         "needed_by": "2027-02-15", "size_qty": {"S": 30, "M": 45, "L": 40, "XL": 10, "XXL": 0}}
PARAMS = {"price_per_m": 45000, "end_allowance_cm": 2, "buffer_pct": 3, "max_layers": 20,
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


def main() -> int:
    if "--tanpa-worker" in sys.argv:
        palsukan_worker()
        print("Mode tanpa worker: angka di bawah PERKIRAAN, bukan hasil Sparrow.\n")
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
            gates = {o["id"]: o["approval"]["approval_id"] for o in run["options"] if o["approval"]}
            if asked == gates:
                continue
            asked = gates
            print(f"\nAgen: {run['summary']}")
            for o in run["options"]:
                if o["id"] in gates:
                    print(f"  {o['id']}. {o['title']}: {o['cost']['fabric_m']} m, hemat {o['cost']['saved_m']} m, "
                          f"{len(o['lays'])} hamparan" + ("  <- rekomendasi" if o["target_id"] == run["recommended"] else ""))
            answer = input(f"Ketik {'/'.join(gates)} untuk menyetujui, atau tulis alasan menolak: ").strip()
            pick = gates.get(answer.upper())
            recommended = next(o["id"] for o in run["options"] if o["target_id"] == run["recommended"])
            runner.decide(pick or gates[recommended], bool(pick), None if pick else answer or "Kurang cocok", "terminal")
            print()
        elif run["status"] in ("done", "stopped", "failed"):
            print(f"\n{run['status']}: {run['message'] or run['error']}")
            if run["locked"]:
                lock = run["locked"]
                reason = approvals.consume(lock["approval_id"], run_id, "marker", lock["target_id"], "x")
                print(f"Coba pakai persetujuan yang sama lagi -> server menolak: {reason}")
            return 0 if run["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
