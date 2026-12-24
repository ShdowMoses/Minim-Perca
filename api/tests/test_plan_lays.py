import random

import pytest

from app.schemas.order import SizeQty
from app.tools.plan_lays import SIZES, PlanError, plan_lays, set_areas_mm2


def produced(option) -> dict:
    return {s: sum(l.ratio.get(s, 0) * l.layers for l in option.lays) for s in SIZES}


def check(style, qty, width, max_layers, max_len):
    options = plan_lays(style, qty, width, max_layers, max_len)
    assert 1 <= len(options) <= 3
    areas = set_areas_mm2(style)
    for o in options:
        assert produced(o) == qty.model_dump()  # FR-06
        for lay in o.lays:
            assert 1 <= lay.layers <= max_layers
            need = sum(areas[s] * n for s, n in lay.ratio.items())
            assert need / ((width * 10 - 20) * 0.8) <= max_len * 1000 + 1e-6
    return options


@pytest.mark.parametrize("style", ["kaos", "kemeja", "rok"])
def test_totals_and_limits_on_random_orders(style):
    rng = random.Random(7)
    for _ in range(60):
        qty = SizeQty(**{s: rng.randint(0, 80) for s in SIZES})
        if qty.total():
            check(style, qty, rng.choice([115, 150, 180]), rng.randint(1, 50), rng.uniform(3, 8))


def test_awkward_numbers():
    check("kaos", SizeQty(S=1, M=97, XXL=13), 150, 30, 4)


def test_single_garment():
    assert len(check("rok", SizeQty(L=1), 150, 50, 4)) == 1


def test_deterministic():
    qty = SizeQty(S=30, M=45, L=40, XL=10)
    assert plan_lays("kaos", qty, 180, 30, 5) == plan_lays("kaos", qty, 180, 30, 5)


@pytest.mark.parametrize("kwargs", [
    {"size_qty": SizeQty()},
    {"max_layers": 0},
    {"max_marker_len_m": 0.1},
    {"fabric_width_cm": 1},
])
def test_rejected(kwargs):
    args = dict(style="kaos", size_qty=SizeQty(M=5), fabric_width_cm=150,
                max_layers=10, max_marker_len_m=4)
    with pytest.raises(PlanError):
        plan_lays(**{**args, **kwargs})