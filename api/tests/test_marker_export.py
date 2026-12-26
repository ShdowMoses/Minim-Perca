import io
import re
import xml.etree.ElementTree as ET

import ezdxf
import pytest

from app.tools.marker_export import export_dxf, export_marker, export_pdf, export_svg, tile_grid

MARKER = {
    "length_mm": 600.0, "fabric_width_mm": 400.0,
    "placements": [{"piece_id": "M-depan", "rotation": 0,
                    "points": [[10, 10], [310, 10], [310, 210], [10, 10]]}],
}


def test_ubin_menutup_seluruh_marker():
    cols, rows, w, h = tile_grid(MARKER, "A4")
    assert (cols, rows, w, h) == (3, 3, 277, 190)
    assert cols * w >= 600 and rows * h >= 400


def test_pdf_sampul_ditambah_ubin():
    pdf = export_pdf(MARKER)
    assert pdf.startswith(b"%PDF")
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 1 + 9


def test_svg_ukuran_asli():
    root = ET.fromstring(export_svg(MARKER))
    assert root.attrib["width"] == "600.0mm" and root.attrib["height"] == "400.0mm"
    assert len(root.findall("{http://www.w3.org/2000/svg}polygon")) == 1


def test_dxf_milimeter_dan_tidak_tercermin():
    doc = ezdxf.read(io.StringIO(export_dxf(MARKER)))
    assert doc.units == 4  # mm
    piece = doc.modelspace().query('LWPOLYLINE[layer=="POTONG"]').first
    assert [(x, y) for x, y, *_ in piece.get_points()] == [(10, 390), (310, 390), (310, 190)]


def test_export_marker_menulis_tiga_file(tmp_path):
    paths = export_marker(MARKER, tmp_path, "uji")
    assert sorted(paths) == ["dxf", "pdf", "svg"]
    assert all(p.stat().st_size > 0 for p in paths.values())


@pytest.mark.parametrize("bad", [
    lambda d: export_marker(MARKER, d, "../x"),
    lambda d: export_pdf(MARKER, "B5"),
    lambda d: export_svg({**MARKER, "placements": []}),
])
def test_masukan_ditolak(tmp_path, bad):
    with pytest.raises(ValueError):
        bad(tmp_path)