"""Nesting satu hamparan kaos lalu ekspor. Butuh Redis dan worker yang hidup.
Dari folder api: python -m scripts.cek_export [A4|A3|A0]
"""
import sys
import time

from app.tools.marker_export import export_marker, tile_grid
from app.tools.nesting_queue import get_nesting_result, run_nesting


def main() -> int:
    paper = sys.argv[1] if len(sys.argv) > 1 else "A4"
    job_id = run_nesting("ekspor", "kaos", {"S": 1, "M": 1}, 180, 10, time_limit_s=20)
    deadline = time.time() + 150
    while (r := get_nesting_result(job_id))["status"] in ("queued", "running"):
        if time.time() > deadline:
            print("Menunggu terlalu lama. Apakah worker hidup?")
            return 1
        time.sleep(2)
    if r["status"] != "done":
        print(f"GAGAL {r.get('error')}")
        return 1
    cols, rows, _, _ = tile_grid(r["marker"], paper)
    print(f"Marker {r['marker']['length_mm']} mm, {cols * rows} lembar {paper} + 1 sampul")
    for path in export_marker(r["marker"], "hasil_export", job_id, paper, "kaos S1 M1").values():
        print(path.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())