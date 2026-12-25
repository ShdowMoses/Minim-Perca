"""Uji ujung ke ujung: plan_lays -> run_nesting -> get_nesting_result -> calc_fabric_cost.
Butuh Redis dan worker yang hidup. Dari folder api: python -m scripts.cek_nesting [detik]
"""
import sys
import time

from app.schemas.order import SizeQty
from app.schemas.plan import LayResult
from app.tools.calc_fabric_cost import calc_fabric_cost, manual_baseline_m
from app.tools.nesting_queue import get_nesting_result, run_nesting
from app.tools.plan_lays import plan_lays

WIDTH_CM, TABLE_M = 180, 10


def main() -> int:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    qty = SizeQty(S=30, M=45, L=40, XL=10)
    option = plan_lays("kaos", qty, WIDTH_CM, 20, TABLE_M)[0]
    jobs = [(run_nesting(f"cek-lay{i}", "kaos", lay.ratio, WIDTH_CM, TABLE_M,
                        time_limit_s=limit), lay)
            for i, lay in enumerate(option.lays, 1)]

    results = []
    deadline = time.time() + len(jobs) * (limit + 15) * 3 + 30
    for job_id, lay in jobs:
        while (r := get_nesting_result(job_id))["status"] in ("queued", "running"):
            if time.time() > deadline:
                print("Menunggu terlalu lama. Apakah worker hidup?")
                return 1
            print(f"{job_id}: {r['status']} {r['progress']}%")
            time.sleep(3)
        if r["status"] != "done":
            print(f"{job_id}: GAGAL {r.get('error')} {r.get('detail', '')}")
            return 1
        m = r["marker"]
        print(f"{job_id}: selesai, {m['length_mm']} mm, efisiensi {m['efficiency_pct']}%, "
            f"{len(m['placements'])} potongan")
        results.append(LayResult(marker_length_mm=m["length_mm"], layers=lay.layers))

    cost = calc_fabric_cost(results, 45000, 2, 3, manual_baseline_m(0.65, qty.total()))
    print(f"Kain {cost.fabric_m} m, manual {cost.baseline_m} m, selisih {cost.saved_m} m (simulasi)")
    return 0


if __name__ == "__main__":
    sys.exit(main())