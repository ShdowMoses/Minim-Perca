"""Periksa ulang keluaran broker terhadap potongan asli sebelum menyimpan marker."""
from collections import Counter
from hashlib import sha256
import json
import math

from shapely.geometry import Polygon
from shapely.strtree import STRtree


class InvalidMarker(ValueError):
    pass


def fingerprint(payload):
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(raw.encode()).hexdigest()


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise InvalidMarker
    return value


def _shape(part, source, length, width, edge):
    points, rot = part["points"], part["rotation"]
    if type(rot) is not int or rot not in (0, 180) or not isinstance(points, list):
        raise InvalidMarker
    original = source["points"]
    if original[0] == original[-1]:
        original = original[:-1]
    if len(points) != len(original) + 1 or points[0] != points[-1]:
        raise InvalidMarker
    # Sparrow menutup poligon dan membulatkan tiap titik ke 0,01 mm.
    sign = 1 if rot == 0 else -1
    dx = _number(points[0][0]) - sign * original[0][0]
    dy = _number(points[0][1]) - sign * original[0][1]
    for point, (x, y) in zip(points[:-1], original, strict=True):
        if not isinstance(point, list) or len(point) != 2:
            raise InvalidMarker
        if abs(_number(point[0]) - dx - sign*x) > .011 or abs(_number(point[1]) - dy - sign*y) > .011:
            raise InvalidMarker
    shape = Polygon(points)
    x0, y0, x1, y1 = shape.bounds
    if (not shape.is_valid or shape.area <= 0 or x0 < -.06 or y0 < edge - .06
            or x1 > length + .11 or y1 > width - edge + .06):
        raise InvalidMarker
    return shape


def validate_marker(params, marker):
    """Tolak hasil cacat, salah bentuk, tumpang tindih atau efisiensi palsu."""
    length = _number(marker["length_mm"])
    width = _number(marker["fabric_width_mm"])
    pct = _number(marker["efficiency_pct"])
    parts = marker["placements"]
    if (not 0 < length <= params["max_marker_length_mm"] or width != params["fabric_width_mm"]
            or not 0 < pct <= 100 or not isinstance(parts, list)):
        raise InvalidMarker
    expected = {piece["piece_id"]: piece for piece in params["pieces"]}
    if Counter(p["piece_id"] for p in parts) != {k: p["quantity"] for k, p in expected.items()}:
        raise InvalidMarker
    shapes = [_shape(p, expected[p["piece_id"]], length, width, params["edge_margin_mm"]) for p in parts]
    spacing = params["spacing_mm"]
    index = STRtree(shapes)
    for i, shape in enumerate(shapes):
        for j in index.query(shape, predicate="dwithin", distance=spacing):
            if j > i and (shape.distance(shapes[j]) < spacing - .07
                          or shape.intersection(shapes[j]).area > .5):
                raise InvalidMarker
    # Worker menghitung BR-05 sebelum panjang dibulatkan ke 0,1 mm.
    area = sum(Polygon(p["points"]).area * p["quantity"] for p in expected.values())
    if abs(100 * area / (width * length) - pct) > .0051 + 5.01 / length:
        raise InvalidMarker
    clean = [{"piece_id": p["piece_id"], "rotation": p["rotation"], "points": p["points"]}
             for p in parts]
    return {"length_mm": length, "fabric_width_mm": width, "efficiency_pct": pct,
            "placements": clean}
