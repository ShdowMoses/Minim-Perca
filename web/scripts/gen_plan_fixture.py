"""Membuat production-plan.json dan markers.json di src/lib/fixtures dari tool backend asli.

Nesting memakai Sparrow lewat spyrrow, lalu diperiksa verify() milik worker.
Butuh: pip install spyrrow shapely pydantic (di venv terpisah, bukan dependency proyek).
Jalankan dari mana saja: python web/scripts/gen_plan_fixture.py (sekitar 1 menit)
"""
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "api"))

import spyrrow

from app.schemas.order import SizeQty
from app.schemas.plan import LayResult
from app.tools.calc_fabric_cost import calc_fabric_cost, manual_baseline_m
from app.tools.get_pattern_set import get_pattern_set
from app.tools.pattern_adapter import to_nesting_pieces
from app.tools.plan_lays import plan_lays, set_areas_mm2

# Paket worker juga bernama "app", jadi dimuat langsung dari berkasnya.
spec = spec_from_file_location("worker_nesting", ROOT / "worker/app/nesting.py")
nesting = module_from_spec(spec)
sys.modules["worker_nesting"] = nesting
spec.loader.exec_module(nesting)

OUT = ROOT / "web/src/lib/fixtures"
STYLE, WIDTH_CM, PRICE = "kaos", 180, 45000
QTY = SizeQty(S=30, M=45, L=40, XL=10)
MAX_LAYERS, TABLE_M = 20, 10
END_CM, BUFFER_PCT, CONSUMPTION_M = 2, 3, 0.65
SHORT_S, LONG_S = 6, 45
AREAS = set_areas_mm2(STYLE)
BASELINE = manual_baseline_m(CONSUMPTION_M, QTY.total())


def nest(job: tuple[str, dict, int]) -> tuple[str, dict]:
    marker_id, ratio, seconds = job
    req = nesting.NestingRequest(
        job_id=marker_id,
        fabric_width_mm=WIDTH_CM * 10,
        max_marker_length_mm=TABLE_M * 1000,
        time_limit_s=seconds,
        pieces=to_nesting_pieces(get_pattern_set(STYLE, list(ratio)).pieces, ratio),
    )
    instance = nesting.build_instance(req)
    items = [
        spyrrow.Item(str(i["id"]), [tuple(pt) for pt in i["shape"]["data"]], i["demand"], nesting.ANGLES)
        for i in instance["items"]
    ]
    config = spyrrow.StripPackingConfig(
        min_items_separation=req.spacing_mm, total_computation_time=seconds,
        num_workers=1, seed=req.seed,
    )
    sol = spyrrow.StripPackingInstance(req.job_id, instance["strip_height"], items).solve(config)
    placed = [
        {"item_id": int(p.id), "transformation": {"rotation": p.rotation, "translation": p.translation}}
        for p in sol.placed_items
    ]
    result = nesting.verify(req, {"strip_width": sol.width, "layout": {"placed_items": placed}})
    for p in result["placements"]:
        p["points"] = [[round(x), round(y)] for x, y in p["points"][:-1]]
    return marker_id, result


def build(slug: str, title: str, lays: list, markers: dict) -> dict:
    out, payload, used, laid = [], [], 0.0, 0.0
    for i, lay in enumerate(lays, 1):
        marker_id = f"mk-demo-001-{slug}{i}"
        result = markers[marker_id]
        out.append({
            "ratio": lay.ratio, "layers": lay.layers,
            "marker": {
                "marker_id": marker_id,
                "length_mm": result["length_mm"],
                "efficiency_pct": result["efficiency_pct"],
            },
        })
        payload.append({"marker_id": marker_id, "ratio": lay.ratio, "layers": lay.layers, **result})
        used += sum(AREAS[s] * n for s, n in lay.ratio.items()) * lay.layers
        laid += WIDTH_CM * 10 * result["length_mm"] * lay.layers
    cost = calc_fabric_cost(
        [LayResult(marker_length_mm=l["marker"]["length_mm"], layers=l["layers"]) for l in out],
        PRICE, END_CM, BUFFER_PCT, BASELINE,
    )
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return {
        "title": title,
        "lays": out,
        "efficiency_pct": round(100 * used / laid, 2),
        "cost": cost.model_dump(mode="json"),
        "approval": {
            "approval_id": f"apv-demo-g1-{slug}",
            "gate": "G1",
            "tool": "lock_marker",
            "target_id": f"opsi-demo-001-{slug}",
            "payload_hash": hashlib.sha256(canonical.encode()).hexdigest(),
        },
    }


def main() -> None:
    options = plan_lays(STYLE, QTY, WIDTH_CM, MAX_LAYERS, TABLE_M)
    shorter = plan_lays(STYLE, QTY, WIDTH_CM, MAX_LAYERS, 4)[0]
    plans = {o.id.lower(): (o.title, o.lays, SHORT_S) for o in options}
    plans["r1"] = ("Marker maksimal 4 m", shorter.lays, SHORT_S)
    plans["r2"] = ("Marker lebih rapat", options[0].lays, LONG_S)

    jobs = [
        (f"mk-demo-001-{slug}{i}", lay.ratio, seconds)
        for slug, (_, lays, seconds) in plans.items()
        for i, lay in enumerate(lays, 1)
    ]
    with ProcessPoolExecutor(max_workers=4) as pool:
        markers = dict(pool.map(nest, sorted(jobs, key=lambda j: -j[2])))
    built = {slug: build(slug, title, lays, markers) for slug, (title, lays, _) in plans.items()}
    for slug, o in built.items():
        print(slug, o["efficiency_pct"], o["cost"], [l["marker"]["length_mm"] for l in o["lays"]])

    fixture = {
        "order_label": "Pesanan #DEMO-001",
        "template_id": STYLE,
        "template_label": "Kaos oblong",
        "fabric_type": "Combed 30s",
        "fabric_width_cm": WIDTH_CM,
        "size_qty": QTY.model_dump(),
        "price_per_m": PRICE,
        "end_allowance_cm": END_CM,
        "buffer_pct": BUFFER_PCT,
        "consumption_m_per_piece": CONSUMPTION_M,
        "options": [{"id": o.id, **built[o.id.lower()]} for o in options],
        "replans": {
            "too_long": {
                "steps": [
                    {"tool": "plan_lays", "text": "Menyusun ulang hamparan, marker maksimal 4 m"},
                    {"tool": "run_nesting", "text": "Menyusun marker baru"},
                ],
                "option": built["r1"],
            },
            "wasteful": {
                "steps": [
                    {"tool": "run_nesting", "text": "Menyusun marker lagi dengan waktu lebih lama"},
                ],
                "option": built["r2"],
            },
        },
    }
    (OUT / "production-plan.json").write_text(
        json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT / "markers.json").write_text(
        json.dumps(markers, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
