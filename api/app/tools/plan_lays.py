"""Menyusun rencana hamparan (FR-06) dengan heuristik greedy. Tidak memakai LLM.

Panjang marker di sini hanya PERKIRAAN dari luas potongan. Nilai pasti datang dari nesting.
"""
from typing import get_args

from app.schemas.order import PatternTemplateId, SizeQty
from app.schemas.pattern import Size
from app.schemas.plan import Lay, PlanOption
from app.tools.get_pattern_set import get_pattern_set

SIZES: tuple[str, ...] = get_args(Size)
NOT_NESTED = ("rib_leher",)  # bahan berbeda, sama dengan pattern_adapter
MAX_TOTAL = 5000


class PlanError(ValueError):
    pass


def set_areas_mm2(style: PatternTemplateId | str, seam_allowance_cm: float = 1.0) -> dict[str, float]:
    """Luas kain satu set (satu baju) per ukuran."""
    areas = dict.fromkeys(SIZES, 0.0)
    for p in get_pattern_set(style, list(SIZES), seam_allowance_cm).pieces:
        if p.name not in NOT_NESTED:
            areas[p.size] += p.area_cm2 * p.qty_per_set * 100
    return areas

def _fill(rem: dict[str, int], layers: int, areas: dict[str, float], capacity: float) -> dict[str, int]:
    """Isi satu marker: tambah set dari ukuran yang sisanya paling banyak, selama masih muat."""
    ratio, used = {}, 0.0
    while True:
        fits = [s for s in SIZES
                if rem[s] - ratio.get(s, 0) * layers >= layers and used + areas[s] <= capacity]
        if not fits:
            return ratio
        size = max(fits, key=lambda s: (rem[s] - ratio.get(s, 0) * layers, areas[s]))
        ratio[size] = ratio.get(size, 0) + 1
        used += areas[size]

def _greedy(qty, areas, capacity, max_layers, prefer_mix: bool) -> list[tuple[dict[str, int], int]]:
    rem, lays = dict(qty), []
    while any(rem.values()):
        best = None
        for layers in range(1, min(max_layers, max(rem.values())) + 1):
            ratio = _fill(rem, layers, areas, capacity)
            if not ratio:
                continue
            sets = sum(ratio.values())
            covered = sets * layers
            score = (sets, covered, layers) if prefer_mix else (covered, layers, sets)
            if best is None or score > best[0]:
                best = (score, ratio, layers)
        _, ratio, layers = best
        for size, n in ratio.items():
            rem[size] -= n * layers
        lays.append((ratio, layers))
    return lays


def plan_lays(
    style: PatternTemplateId | str,
    size_qty: SizeQty,
    fabric_width_cm: float,
    max_layers: int,
    max_marker_len_m: float,
    assumed_efficiency: float = 0.80,
    edge_margin_mm: float = 10,
    seam_allowance_cm: float = 1.0,
) -> list[PlanOption]:
    """Mengembalikan 1-3 opsi berbeda. Kalau nesting melebihi panjang meja,
    panggil lagi dengan assumed_efficiency yang lebih rendah."""
    qty = size_qty.model_dump()
    if not 0 < size_qty.total() <= MAX_TOTAL:
        raise PlanError(f"Total pesanan harus 1-{MAX_TOTAL}")
    if max_layers < 1 or max_marker_len_m <= 0 or not 0 < assumed_efficiency <= 1:
        raise PlanError("Parameter lapis, panjang meja, atau efisiensi tidak valid")
    width = fabric_width_cm * 10 - 2 * edge_margin_mm
    if width <= 0:
        raise PlanError("Lebar kain terlalu kecil")

    areas = set_areas_mm2(style, seam_allowance_cm)
    variants = [
        ("Utamakan hamparan sedikit", 1.0, False),
        ("Ukuran lebih dicampur per marker", 1.0, True),
        ("Marker lebih pendek", 0.7, False),
    ]
    options, seen = [], set()
    for title, factor, prefer_mix in variants:
        capacity = width * max_marker_len_m * 1000 * factor * assumed_efficiency
        too_big = [s for s in SIZES if qty[s] and areas[s] > capacity]
        if too_big:
            if factor == 1.0:
                raise PlanError(f"Satu set ukuran {too_big[0]} tidak muat di meja")
            continue
        lays = _greedy(qty, areas, capacity, max_layers, prefer_mix)
        key = tuple(sorted((tuple(sorted(r.items())), n) for r, n in lays))
        if key in seen:
            continue
        seen.add(key)
        options.append(PlanOption(
            id="ABC"[len(options)],
            title=title,
            lays=[
                Lay(
                    ratio={s: r[s] for s in SIZES if s in r},
                    layers=n,
                    est_marker_length_m=round(
                        sum(areas[s] * c for s, c in r.items()) / (width * assumed_efficiency) / 1000, 2),
                )
                for r, n in lays
            ],
        ))
    return options