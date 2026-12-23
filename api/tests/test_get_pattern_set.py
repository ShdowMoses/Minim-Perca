import pytest
from shapely.geometry import Polygon

from app.tools.get_pattern_set import LIBRARY, _parse_path, get_pattern_set
from scripts.gen_patterns import SIZES, STYLES, build, line_length, to_svg

EXPECTED_QTY = {
    "kaos": {"badan_depan": 1, "badan_belakang": 1, "lengan": 2, "rib_leher": 1},
    "kemeja": {"depan_kanan": 1, "depan_kiri": 1, "belakang": 1, "bahu": 2, "lengan": 2,
               "daun_kerah": 2, "kaki_kerah": 2, "saku": 1},
    "rok": {"depan": 1, "belakang_kanan": 1, "belakang_kiri": 1, "ban_pinggang": 1},
}


def garment_area(style: str, size: str, seam: float = 1.0) -> float:
    return sum(p.area_cm2 * p.qty_per_set for p in get_pattern_set(style, [size], seam).pieces)


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("size", SIZES)
def test_library_complete_and_valid(style: str, size: str) -> None:
    result = get_pattern_set(style, [size])
    assert {p.name: p.qty_per_set for p in result.pieces} == EXPECTED_QTY[style]
    for p in result.pieces:
        shape = Polygon(p.polygon_mm)
        assert shape.is_valid
        assert p.grain_angle_deg == 90
        assert p.area_cm2 == pytest.approx(shape.area / 100, abs=0.5)


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("size", SIZES)
def test_svg_files_match_generator(style: str, size: str) -> None:
    saved = (LIBRARY / style / f"{size}.svg").read_text(encoding="utf-8")
    assert saved == to_svg(style, size), "jalankan: python -m scripts.gen_patterns"


@pytest.mark.parametrize("style", STYLES)
def test_bigger_size_needs_more_fabric(style: str) -> None:
    areas = [garment_area(style, s) for s in SIZES]
    assert areas == sorted(set(areas))


def test_kaos_m_matches_size_chart() -> None:
    # Ukuran M: lebar dada 50 cm, panjang 70 cm (+1,5 cm kelim). Tanpa kampuh.
    front = get_pattern_set("kaos", ["M"], 0).pieces[0]
    xs, ys = zip(*front.polygon_mm)
    assert max(xs) - min(xs) == pytest.approx(500)
    assert max(ys) - min(ys) == pytest.approx(715)


@pytest.mark.parametrize("size", SIZES)
def test_kaos_sleeve_fits_armhole(size: str) -> None:
    pieces = build("kaos", size)
    # kerung = titik 11-21 di setengah badan; kepala lengan = 11 titik pertama setengah lengan
    armholes = sum(line_length(pieces[n][1][11:22]) for n in ("badan_depan", "badan_belakang"))
    assert 2 * line_length(pieces["lengan"][1][:11]) == pytest.approx(armholes, rel=0.01)


def test_seam_allowance_grows_piece() -> None:
    def width(seam: float) -> float:
        xs = [x for x, _ in get_pattern_set("rok", ["M"], seam).pieces[0].polygon_mm]
        return max(xs) - min(xs)

    assert width(1.5) - width(0) == pytest.approx(30, abs=0.5)


def test_sizes_keep_order_without_duplicates() -> None:
    pieces = get_pattern_set("kaos", ["L", "S", "L"]).pieces
    assert list(dict.fromkeys(p.size for p in pieces)) == ["L", "S"]
    assert len(pieces) == 8


@pytest.mark.parametrize(
    ("style", "sizes", "seam"),
    [("jaket", ["M"], 1), ("kaos", ["3XL"], 1), ("kaos", [], 1), ("kaos", ["M"], -1), ("kaos", ["M"], 9)],
)
def test_bad_input_rejected(style: str, sizes: list, seam: float) -> None:
    with pytest.raises(ValueError):
        get_pattern_set(style, sizes, seam)


def test_curved_path_rejected() -> None:
    with pytest.raises(ValueError):
        _parse_path("M0,0 C1,1 2,2 3,3 Z")
