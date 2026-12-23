"""Membuat pustaka pola SVG: 3 model x 5 ukuran di app/patterns/<model>/<ukuran>.svg.

Jalankan dari folder api:  python -m scripts.gen_patterns

Pola digambar sendiri (bukan salinan pola komersial). Satuan milimeter, sumbu y ke bawah,
arah serat vertikal. Garis pola = garis jahit; kampuh ditambahkan oleh get_pattern_set.
HEM adalah tambahan kelim yang sudah termasuk di garis pola.
"""
from math import dist
from pathlib import Path

LIBRARY = Path(__file__).resolve().parents[1] / "app" / "patterns"
SIZES = ("S", "M", "L", "XL", "XXL")
GAP = 40  # jarak antar potongan di gambar SVG

Point = tuple[float, float]
Pieces = dict[str, tuple[int, list[Point]]]  # nama -> (jumlah per baju, titik)

# Ukuran jadi dalam mm, urutan S, M, L, XL, XXL.
KAOS = {
    "chest": (480, 500, 520, 540, 560),  # lebar dada (ketiak ke ketiak)
    "length": (680, 700, 720, 740, 760),
    "shoulder": (420, 440, 460, 480, 500),
    "armhole": (230, 240, 250, 260, 270),  # dalam kerung lengan dari titik bahu tertinggi
    "neck": (82, 85, 88, 91, 94),  # setengah lebar leher
    "sleeve": (220, 230, 240, 250, 260),
}
KEMEJA = {
    "chest": (510, 530, 550, 570, 590),
    "length": (680, 700, 720, 740, 760),
    "shoulder": (440, 460, 480, 500, 520),
    "armhole": (245, 255, 265, 275, 285),
    "neck": (73, 75, 77, 79, 81),
    "sleeve": (230, 240, 250, 260, 270),
}
ROK = {
    "waist": (680, 740, 780, 840, 900),  # lingkar
    "hip": (960, 1000, 1040, 1080, 1120),  # lingkar
    "length": (600, 600, 600, 600, 600),
}


def curve(p0: Point, p1: Point, p2: Point, p3: Point, n: int = 10) -> list[Point]:
    """Titik-titik kurva Bezier kubik dari p0 ke p3."""
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t**3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def line_length(points: list[Point]) -> float:
    return sum(dist(a, b) for a, b in zip(points, points[1:]))


def flip(points: list[Point]) -> list[Point]:
    return [(-x, y) for x, y in reversed(points)]


def unfold(half: list[Point]) -> list[Point]:
    """Setengah pola (tengah di x=0) dibuka jadi pola utuh."""
    return half + flip(half)


def rect(width: float, height: float) -> list[Point]:
    return [(0, 0), (width, 0), (width, height), (0, height)]


def neckline(neck: float, drop: float) -> list[Point]:
    """Garis leher dari tengah badan ke titik bahu tertinggi (neck, 0)."""
    return curve((0, drop), (neck * 0.6, drop), (neck, drop * 0.55), (neck, 0))


def armhole(shoulder: float, slope: float, chest: float, depth: float, scoop: float) -> list[Point]:
    """Kerung lengan dari ujung bahu ke ketiak."""
    return curve((shoulder, slope), (shoulder - scoop, slope + (depth - slope) * 0.55),
                 (shoulder - scoop, depth), (chest, depth))


def sleeve(total_armhole: float, cap: float, length: float, taper: float) -> list[Point]:
    """Lengan simetris; lebarnya dicari supaya panjang kepala lengan = kerung lengan."""
    def half_cap(b: float) -> list[Point]:
        return curve((0, 0), (b * 0.5, 0), (b * 0.55, cap), (b, cap))

    lo, hi = 50.0, 400.0
    for _ in range(50):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if line_length(half_cap(mid)) < total_armhole / 2 else (lo, mid)
    return unfold(half_cap(lo) + [(lo - taper, length)])


def split_at_y(points: list[Point], y: float) -> tuple[list[Point], list[Point]]:
    """Memotong garis yang turun pada ketinggian y."""
    for i, (a, b) in enumerate(zip(points, points[1:])):
        if a[1] <= y < b[1]:
            t = (y - a[1]) / (b[1] - a[1])
            cut = (a[0] + t * (b[0] - a[0]), y)
            return points[: i + 1] + [cut], [cut] + points[i + 1:]
    raise ValueError(f"y={y} di luar garis")


def kaos(m: dict[str, float]) -> Pieces:
    hem, slope = 15, 40
    chest, shoulder, bottom = m["chest"] / 2, m["shoulder"] / 2, m["length"] + hem
    neck_f, neck_b = neckline(m["neck"], 95), neckline(m["neck"], 20)
    arm_f = armhole(shoulder, slope, chest, m["armhole"], 22)
    arm_b = armhole(shoulder, slope, chest, m["armhole"], 14)
    rib = 2 * (line_length(neck_f) + line_length(neck_b)) * 0.88  # rib ditarik saat dijahit
    return {
        "badan_depan": (1, unfold(neck_f + arm_f + [(chest, bottom)])),
        "badan_belakang": (1, unfold(neck_b + arm_b + [(chest, bottom)])),
        "lengan": (2, sleeve(line_length(arm_f) + line_length(arm_b), 105, m["sleeve"] + hem, 15)),
        "rib_leher": (1, rect(rib, 50)),
    }


def kemeja(m: dict[str, float]) -> Pieces:
    hem, slope, yoke, placket = 10, 45, 90, 65
    chest, shoulder, bottom = m["chest"] / 2, m["shoulder"] / 2, m["length"] + hem
    neck_f, neck_b = neckline(m["neck"], 78), neckline(m["neck"], 20)
    arm_f = armhole(shoulder, slope, chest, m["armhole"], 25)
    arm_b = armhole(shoulder, slope, chest, m["armhole"], 16)
    arm_yoke, arm_back = split_at_y(arm_b, yoke)
    neck = 2 * (line_length(neck_f) + line_length(neck_b))
    front = [(-placket, 78)] + neck_f + arm_f + [(chest, bottom), (-placket, bottom)]
    return {
        "depan_kanan": (1, front),
        "depan_kiri": (1, flip(front)),
        "belakang": (1, unfold(arm_back + [(chest, bottom)])),
        "bahu": (2, unfold(neck_b + arm_yoke)),
        "lengan": (2, sleeve(line_length(arm_f) + line_length(arm_b), 115, m["sleeve"] + 25, 15)),
        "daun_kerah": (2, unfold([(neck / 2, 0), (neck / 2 + 15, 70), (0, 55)])),
        "kaki_kerah": (2, unfold([(neck / 2 + 5, 0), (neck / 2 + 15, 12), (neck / 2 + 15, 35)])),
        "saku": (1, [(0, 0), (120, 0), (120, 150), (60, 170), (0, 150)]),
    }


def rok(m: dict[str, float]) -> Pieces:
    hem, dart, hip_y, vent_w, vent_h = 25, 25, 200, 40, 180
    waist, hip, bottom = m["waist"] / 4 + dart, m["hip"] / 4, m["length"] + hem
    side = curve((waist, 0), (waist + (hip - waist) * 0.7, hip_y * 0.35),
                 (hip, hip_y * 0.7), (hip, hip_y))
    half = [(0, 10)] + side + [(hip - 10, bottom)]
    back = half + [(-vent_w, bottom), (-vent_w, bottom - vent_h), (0, bottom - vent_h)]
    return {
        "depan": (1, unfold(half)),
        "belakang_kanan": (1, back),
        "belakang_kiri": (1, flip(back)),
        "ban_pinggang": (1, rect(m["waist"] + 30, 80)),
    }


STYLES = {"kaos": (kaos, KAOS), "kemeja": (kemeja, KEMEJA), "rok": (rok, ROK)}


def build(style: str, size: str) -> Pieces:
    draft, table = STYLES[style]
    i = SIZES.index(size)
    return draft({name: values[i] for name, values in table.items()})


def clean(points: list[Point]) -> list[Point]:
    """Geser ke (0, 0), bulatkan 0,1 mm, buang titik ganda."""
    x0, y0 = min(x for x, _ in points), min(y for _, y in points)
    out: list[Point] = []
    for x, y in points:
        p = (round(x - x0, 1), round(y - y0, 1))
        if not out or p != out[-1]:
            out.append(p)
    return out[:-1] if out[0] == out[-1] else out


def to_svg(style: str, size: str) -> str:
    body, x, height = [], GAP, 0.0
    for name, (qty, raw) in build(style, size).items():
        pts = clean(raw)
        w, h = max(p[0] for p in pts), max(p[1] for p in pts)
        d = "M" + " L".join(f"{px:g},{py:g}" for px, py in pts) + " Z"
        body.append(
            f'  <g id="{name}" data-qty="{qty}" data-grain="90" transform="translate({x:g} {GAP})">\n'
            f'    <path d="{d}" fill="none" stroke="#111" stroke-width="2"/>\n'
            f'    <line x1="{w / 2:g}" y1="{h * 0.35:g}" x2="{w / 2:g}" y2="{h * 0.85:g}"'
            f' stroke="#c00" stroke-width="2"/>\n'
            f'    <text x="{w / 2:g}" y="{h + 28:g}" font-size="22" text-anchor="middle">'
            f"{name} x{qty}</text>\n  </g>"
        )
        x, height = x + w + GAP, max(height, h)
    width, height = round(x, 1), round(height + 2 * GAP, 1)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}mm" height="{height:g}mm" '
        f'viewBox="0 0 {width:g} {height:g}" data-style="{style}" data-size="{size}">\n'
        + "\n".join(body) + "\n</svg>\n"
    )


def main() -> None:
    for style in STYLES:
        folder = LIBRARY / style
        folder.mkdir(parents=True, exist_ok=True)
        for size in SIZES:
            (folder / f"{size}.svg").write_text(to_svg(style, size), encoding="utf-8", newline="\n")
    print(f"{len(STYLES) * len(SIZES)} file SVG ditulis ke {LIBRARY}")


if __name__ == "__main__":
    main()
