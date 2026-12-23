import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import get_args

from shapely.geometry import Polygon

from app.schemas.order import PatternTemplateId
from app.schemas.pattern import PatternPiece, PatternSet, Size

LIBRARY = Path(__file__).resolve().parents[1] / "patterns"
SVG = "{http://www.w3.org/2000/svg}"
MAX_SEAM_CM = 3.0


def _parse_path(d: str) -> list[tuple[float, float]]:
    """Membaca path SVG yang hanya berisi garis lurus absolut (M, L, Z)."""
    if set(re.findall(r"[A-Za-z]", d)) - set("MLZ"):
        raise ValueError("Pola hanya boleh memakai perintah path M, L, dan Z")
    nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", d)]
    return list(zip(nums[::2], nums[1::2]))


def _load_size(style: PatternTemplateId, size: Size, seam_mm: float) -> list[PatternPiece]:
    root = ET.parse(LIBRARY / style.value / f"{size}.svg").getroot()
    pieces = []
    for group in root.iter(f"{SVG}g"):
        shape = Polygon(_parse_path(group.find(f"{SVG}path").attrib["d"]))
        if seam_mm:
            shape = shape.buffer(seam_mm, join_style="mitre", mitre_limit=2).simplify(0.2)
        pieces.append(
            PatternPiece(
                name=group.attrib["id"],
                size=size,
                qty_per_set=int(group.attrib["data-qty"]),
                polygon_mm=[(round(x, 1), round(y, 1)) for x, y in shape.exterior.coords[:-1]],
                grain_angle_deg=int(group.attrib["data-grain"]),
                area_cm2=round(shape.area / 100, 1),
            )
        )
    return pieces


def get_pattern_set(
    style: PatternTemplateId | str, sizes: list[Size], seam_allowance_cm: float = 1.0
) -> PatternSet:
    """Mengambil potongan pola untuk satu model dan beberapa ukuran, lengkap dengan kampuh.

    Serat kain sejajar PANJANG kain. Potongan disimpan tegak (serat 90 derajat), jadi putar
    90 derajat dulu sebelum nesting kalau panjang kain ada di sumbu x, seperti di sparrow.
    """
    style = PatternTemplateId(style)
    unknown = [s for s in sizes if s not in get_args(Size)]
    if not sizes or unknown:
        raise ValueError(f"Ukuran harus dari {get_args(Size)}, diterima: {sizes}")
    if not 0 <= seam_allowance_cm <= MAX_SEAM_CM:
        raise ValueError(f"Kampuh harus 0-{MAX_SEAM_CM:g} cm, diterima: {seam_allowance_cm}")

    pieces = [
        piece
        for size in dict.fromkeys(sizes)  # buang ukuran ganda, urutan tetap
        for piece in _load_size(style, size, seam_allowance_cm * 10)
    ]
    return PatternSet(style=style, seam_allowance_cm=seam_allowance_cm, pieces=pieces)
