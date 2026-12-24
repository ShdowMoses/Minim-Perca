"""Membuat src/lib/fixtures/production-plan.json dari tool backend asli.

Panjang marker masih sintetis (efisiensi BR-05 sekitar 81%) sampai run_nesting tersambung.
Jalankan dari folder api: python ../web/scripts/gen_plan_fixture.py
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from app.schemas.order import SizeQty
from app.schemas.plan import LayResult
from app.tools.calc_fabric_cost import calc_fabric_cost, manual_baseline_m
from app.tools.plan_lays import plan_lays, set_areas_mm2

OUT = Path(__file__).resolve().parents[1] / "src/lib/fixtures/production-plan.json"
STYLE, WIDTH_CM, PRICE = "kaos", 180, 45000
QTY = SizeQty(S=30, M=45, L=40, XL=10)
MAX_LAYERS, TABLE_M = 20, 10
END_CM, BUFFER_PCT, CONSUMPTION_M = 2, 3, 0.65
AREAS = set_areas_mm2(STYLE)
BASELINE = manual_baseline_m(CONSUMPTION_M, QTY.total())


def nested_efficiency(sets: int, bonus: float) -> float:
    base = 0.74 if sets == 1 else 0.80 if sets <= 5 else 0.815
    return base + bonus


def build(option, slug: str, title: str, bonus: float = 0.0) -> dict:
    lays, markers, used, laid = [], [], 0.0, 0.0
    for i, lay in enumerate(option.lays, 1):
        area = sum(AREAS[s] * n for s, n in lay.ratio.items())
        length = round(area / (WIDTH_CM * 10 * nested_efficiency(sum(lay.ratio.values()), bonus)), 1)
        marker = {
            "marker_id": f"mk-demo-001-{slug}{i}",
            "length_mm": length,
            "efficiency_pct": round(100 * area / (WIDTH_CM * 10 * length), 2),
        }
        markers.append({**marker, "ratio": lay.ratio, "layers": lay.layers})
        lays.append({"ratio": lay.ratio, "layers": lay.layers, "marker": marker})
        used += area * lay.layers
        laid += WIDTH_CM * 10 * length * lay.layers
    cost = calc_fabric_cost(
        [LayResult(marker_length_mm=l["marker"]["length_mm"], layers=l["layers"]) for l in lays],
        PRICE, END_CM, BUFFER_PCT, BASELINE,
    )
    payload = json.dumps(markers, sort_keys=True, separators=(",", ":"))
    return {
        "title": title,
        "lays": lays,
        "efficiency_pct": round(100 * used / laid, 2),
        "cost": cost.model_dump(mode="json"),
        "approval": {
            "approval_id": f"apv-demo-g1-{slug}",
            "gate": "G1",
            "tool": "lock_marker",
            "target_id": f"opsi-demo-001-{slug}",
            "payload_hash": hashlib.sha256(payload.encode()).hexdigest(),
        },
    }


options = plan_lays(STYLE, QTY, WIDTH_CM, MAX_LAYERS, TABLE_M)
shorter = plan_lays(STYLE, QTY, WIDTH_CM, MAX_LAYERS, 4)[0]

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
    "options": [{"id": o.id, **build(o, o.id.lower(), o.title)} for o in options],
    "replans": {
        "too_long": {
            "steps": [
                {"tool": "plan_lays", "text": "Menyusun ulang hamparan, marker maksimal 4 m"},
                {"tool": "run_nesting", "text": "Menyusun marker baru"},
            ],
            "option": build(shorter, "r1", "Marker maksimal 4 m"),
        },
        "wasteful": {
            "steps": [
                {"tool": "run_nesting", "text": "Menyusun marker lagi dengan waktu lebih lama"},
            ],
            "option": build(options[0], "r2", "Marker lebih rapat", bonus=0.012),
        },
    },
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
