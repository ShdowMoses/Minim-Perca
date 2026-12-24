import pytest
from shapely.geometry import Polygon

from app.tools.get_pattern_set import get_pattern_set
from app.tools.pattern_adapter import to_nesting_pieces


@pytest.mark.parametrize("style", ["kaos", "kemeja", "rok"])
def test_rotated_without_mirroring(style: str) -> None:
    source = [p for p in get_pattern_set(style, ["M"]).pieces if p.name != "rib_leher"]
    result = to_nesting_pieces(source, {"M": 2})
    assert len(result) == len(source)
    for before, after in zip(source, result):
        a, b = Polygon(before.polygon_mm), Polygon(after["points"])
        assert after["quantity"] == before.qty_per_set * 2
        assert b.area == pytest.approx(a.area, rel=1e-4)
        assert a.exterior.is_ccw == b.exterior.is_ccw  # cermin akan membalik arah putar
        ax0, ay0, ax1, ay1 = a.bounds
        _, _, bx1, by1 = b.bounds
        assert (bx1, by1) == pytest.approx((ay1 - ay0, ax1 - ax0), abs=0.2)


def test_rib_and_unused_sizes_excluded() -> None:
    result = to_nesting_pieces(get_pattern_set("kaos", ["S", "M"]).pieces, {"M": 1})
    assert [p["piece_id"] for p in result] == ["M-badan_depan", "M-badan_belakang", "M-lengan"]
