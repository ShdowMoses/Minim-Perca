"""Ubah PatternPiece (tegak, serat 90 derajat) menjadi Piece untuk nesting (serat sejajar x)."""


def to_nesting_pieces(pattern_pieces, sets_per_size: dict[str, int], exclude=("rib_leher",)) -> list[dict]:
    out = []
    for p in pattern_pieces:
        sets = sets_per_size.get(p.size, 0)
        if sets == 0 or p.name in exclude:
            continue
        if p.grain_angle_deg != 90:
            raise ValueError(f"Arah serat belum didukung: {p.name}")
        # Putar 90 derajat. Jangan hanya menukar x dan y, karena itu mencerminkan potongan.
        points = [(y, -x) for x, y in p.polygon_mm]
        min_x = min(x for x, _ in points)
        min_y = min(y for _, y in points)
        out.append({
            "piece_id": f"{p.size}-{p.name}",
            "points": [(round(x - min_x, 1), round(y - min_y, 1)) for x, y in points],
            "quantity": p.qty_per_set * sets,
        })
    return out
