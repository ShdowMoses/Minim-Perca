"""Adapter Sparrow: validasi masukan, jalankan CLI, verifikasi hasil.
Koordinat dalam mm. Sumbu x = panjang kain (arah serat), sumbu y = lebar kain.
"""
import itertools
import json
import math
import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from shapely import affinity
from shapely.geometry import Polygon

ANGLES = [0, 180]  # BR-03


class NestingError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)  # salah ketik field = error


class Piece(Strict):
    piece_id: str                      # mis. "M-depan"
    points: list[tuple[float, float]]  # sudah termasuk kampuh, serat sejajar x
    quantity: int = Field(gt=0)        # rasio ukuran x jumlah per set


class NestingRequest(Strict):
    job_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    fabric_width_mm: float = Field(ge=500, le=3200)
    edge_margin_mm: float = Field(default=10, ge=0, le=100)
    spacing_mm: float = Field(default=2, ge=0, le=50)
    max_marker_length_mm: float = Field(gt=0)
    time_limit_s: int = Field(default=60, ge=1, le=300)
    seed: int = Field(default=42, ge=0)
    pieces: list[Piece] = Field(min_length=1)


def build_instance(req: NestingRequest) -> dict:
    items = []
    for i, p in enumerate(req.pieces):
        poly = Polygon(p.points)
        if not poly.is_valid or poly.area <= 0:
            raise NestingError("INVALID_PIECE", p.piece_id)
        items.append({
            "id": i,
            "demand": p.quantity,
            "orientation": {"rotation": {"mode": "discrete", "angles": ANGLES}},
            "shape": {"type": "simple_polygon", "data": [list(pt) for pt in p.points]},
        })
    return {
        "name": req.job_id,
        "strip_height": req.fabric_width_mm - 2 * req.edge_margin_mm,
        "min_item_separation": req.spacing_mm,
        "items": items,
    }


def verify(req: NestingRequest, solution: dict) -> dict:
    length = solution["strip_width"]
    if not math.isfinite(length) or length <= 0:
        raise NestingError("INVALID_LENGTH")
    usable = req.fabric_width_mm - 2 * req.edge_margin_mm
    tol = 0.05
    shapes, placements, count = [], [], [0] * len(req.pieces)
    for item in solution["layout"]["placed_items"]:
        i, tr = item["item_id"], item["transformation"]
        if type(i) is not int or not 0 <= i < len(req.pieces):
            raise NestingError("INVALID_PIECE")
        angle = tr["rotation"]
        if not math.isfinite(angle):
            raise NestingError("BAD_ORIENTATION")
        rot = round(angle) % 360
        if rot not in ANGLES or abs(angle - round(angle)) > 1e-5 or tr.get("reflected"):
            raise NestingError("BAD_ORIENTATION", req.pieces[i].piece_id)
        if len(tr["translation"]) != 2 or not all(math.isfinite(v) for v in tr["translation"]):
            raise NestingError("OUT_OF_BOUNDS")
        g = affinity.rotate(Polygon(req.pieces[i].points), tr["rotation"], origin=(0, 0))
        g = affinity.translate(g, *tr["translation"])
        x0, y0, x1, y1 = g.bounds
        if x0 < -tol or y0 < -tol or x1 > length + tol or y1 > usable + tol:
            raise NestingError("OUT_OF_BOUNDS", req.pieces[i].piece_id)
        shapes.append(g)
        count[i] += 1
        g_full = affinity.translate(g, 0, req.edge_margin_mm)
        placements.append({"piece_id": req.pieces[i].piece_id, "rotation": rot,
                        "points": [[round(x, 2), round(y, 2)] for x, y in g_full.exterior.coords]})
    if count != [p.quantity for p in req.pieces]:
        raise NestingError("QUANTITY_MISMATCH")
    for a, b in itertools.combinations(shapes, 2):
        if a.distance(b) < req.spacing_mm - tol or a.intersection(b).area > 0.5:
            raise NestingError("COLLISION")
    if length > req.max_marker_length_mm:
        raise NestingError("MARKER_TOO_LONG", f"{length:.0f} mm")
    efficiency = 100 * sum(s.area for s in shapes) / (req.fabric_width_mm * length)  # BR-05
    return {"length_mm": round(length, 1), "efficiency_pct": round(efficiency, 2),
            "placements": placements}


def run_nesting(req: NestingRequest, binary: str = "sparrow") -> dict:
    instance = build_instance(req)
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "input.json").write_text(json.dumps(instance))
        cmd = [binary, "-i", "input.json", "-t", str(req.time_limit_s),
            "-s", str(req.seed), "--workers", "1"]
        try:
            proc = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True,
                                timeout=req.time_limit_s + 15)
        except subprocess.TimeoutExpired:
            raise NestingError("TIMEOUT")
        out = Path(tmp, "output", f"final_{req.job_id}.json")
        if proc.returncode != 0 or not out.exists():
            raise NestingError("SPARROW_FAILED", proc.stderr[-500:])
        return verify(req, json.loads(out.read_text())["solution"])
