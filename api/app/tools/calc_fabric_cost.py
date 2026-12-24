"""Kebutuhan dan biaya kain (FR-11, BR-04, BR-06)."""
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from app.schemas.plan import FabricCost, LayResult

CENT = Decimal("0.01")


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _rupiah(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def calc_fabric_cost(
    lays: list[LayResult],
    price_per_m: Decimal | int,
    end_allowance_cm: float,
    buffer_pct: float,
    baseline_m: Decimal | float | None = None,
) -> FabricCost:
    if not lays:
        raise ValueError("Belum ada hasil nesting")
    if price_per_m is None or _dec(price_per_m) <= 0:
        raise ValueError("Harga kain belum ada di tabel referensi")
    if end_allowance_cm < 0 or buffer_pct < 0:
        raise ValueError("Kelonggaran dan cadangan tidak boleh negatif")

    end_m = _dec(end_allowance_cm) / 100
    raw = sum((_dec(l.marker_length_mm) / 1000 + end_m) * l.layers for l in lays)
    # Dibulatkan ke atas per 1 cm supaya kain yang dibeli tidak kurang.
    fabric = (raw * (1 + _dec(buffer_pct) / 100)).quantize(CENT, rounding=ROUND_CEILING)
    price = _dec(price_per_m)
    result = FabricCost(fabric_m=fabric, cost_rp=_rupiah(fabric * price))
    if baseline_m is not None:
        base = _dec(baseline_m).quantize(CENT, rounding=ROUND_HALF_UP)
        result.baseline_m = base
        result.saved_m = base - fabric
        result.saved_rp = _rupiah(result.saved_m * price)
    return result


def manual_baseline_m(consumption_m_per_piece: float, total_pieces: int) -> Decimal:
    """BR-06: konsumsi per potong x jumlah potong. Hanya pembanding."""
    if consumption_m_per_piece <= 0 or total_pieces <= 0:
        raise ValueError("Konsumsi dan jumlah potong harus lebih dari nol")
    return _dec(consumption_m_per_piece) * total_pieces