from decimal import Decimal

import pytest

from app.schemas.plan import LayResult
from app.tools.calc_fabric_cost import calc_fabric_cost, manual_baseline_m

LAYS = [LayResult(marker_length_mm=2620, layers=10), LayResult(marker_length_mm=9680, layers=5)]


def test_br04_by_hand():
    out = calc_fabric_cost(LAYS, 45000, end_allowance_cm=2, buffer_pct=3, baseline_m=81.2)
    assert out.fabric_m == Decimal("77.15")
    assert out.cost_rp == 3_471_750
    assert out.saved_m == Decimal("4.05")
    assert out.saved_rp == 182_250


def test_worse_than_manual_is_negative():
    out = calc_fabric_cost(LAYS, 45000, 0, 0, baseline_m=70)
    assert out.saved_m == Decimal("-4.60")
    assert out.saved_rp == -207_000


def test_without_baseline():
    assert calc_fabric_cost(LAYS, 45000, 0, 0).saved_rp is None


@pytest.mark.parametrize("args", [
    ([], 45000, 2, 3), (LAYS, None, 2, 3), (LAYS, 0, 2, 3), (LAYS, 45000, -1, 3), (LAYS, 45000, 2, -3),
])
def test_rejected(args):
    with pytest.raises(ValueError):
        calc_fabric_cost(*args)


def test_manual_baseline():
    assert manual_baseline_m(0.65, 125) == Decimal("81.25")