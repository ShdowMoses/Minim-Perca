"""Ekspor marker ke SVG, PDF ubin skala 1:1, dan DXF (FR-10).

Masukan: marker hasil get_nesting_result (length_mm, fabric_width_mm, placements).
Koordinat marker dalam mm dengan arah y ke bawah (seperti SVG). PDF dan DXF memakai
y ke atas, jadi y dibalik supaya potongan tidak tercermin.

Modul ini hanya membuat file. Penguncian marker (G1) dilakukan lock_marker di server.
"""
import io
import math
import re
from pathlib import Path

import ezdxf
from ezdxf import units
from reportlab.lib.pagesizes import A0, A3, A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from shapely.geometry import Polygon, box

PAPERS = {"A4": landscape(A4), "A3": landscape(A3), "A0": landscape(A0)}
MARGIN_MM = 10      # di luar area cetak kebanyakan printer
LABEL_MM = 30       # tinggi teks maksimal untuk nama potongan
CALIBRATION_MM = 100


def _label_point(points) -> tuple[float, float]:
    """Titik yang pasti berada di dalam potongan, juga untuk bentuk cekung."""
    p = Polygon(points).representative_point()
    return p.x, p.y


def _label_height(points, text: str) -> float:
    """Tinggi teks terbesar (maksimal LABEL_MM) yang masih muat di dalam potongan."""
    shape = Polygon(points)
    x, y = _label_point(points)
    height = LABEL_MM
    while height > 5:
        half_w, half_h = 0.3 * height * len(text), 0.5 * height
        if shape.contains(box(x - half_w, y - half_h, x + half_w, y + half_h)):
            break
        height -= 1
    return height


def _check(marker: dict) -> None:
    if not marker.get("placements"):
        raise ValueError("Marker kosong")
    if marker.get("length_mm", 0) <= 0 or marker.get("fabric_width_mm", 0) <= 0:
        raise ValueError("Ukuran marker tidak valid")


def export_svg(marker: dict) -> str:
    _check(marker)
    length, width = marker["length_mm"], marker["fabric_width_mm"]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{length}mm" height="{width}mm" '
        f'viewBox="0 0 {length} {width}">',
        f'<rect width="{length}" height="{width}" fill="none" stroke="gray" stroke-width="1"/>',
    ]
    for p in marker["placements"]:
        points = " ".join(f"{x},{y}" for x, y in p["points"])
        x, y = _label_point(p["points"])
        size = _label_height(p["points"], p["piece_id"])
        parts.append(f'<polygon points="{points}" fill="none" stroke="black" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" '
                    f'text-anchor="middle" dominant-baseline="central">{p["piece_id"]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def export_dxf(marker: dict) -> str:
    """DXF dalam milimeter. Layer: POTONG, LABEL, KAIN."""
    _check(marker)
    length, width = marker["length_mm"], marker["fabric_width_mm"]
    doc = ezdxf.new("R2010")
    doc.units = units.MM
    for name, color in (("POTONG", 7), ("LABEL", 3), ("KAIN", 8)):
        doc.layers.add(name, color=color)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (length, 0), (length, width), (0, width)],
                    close=True, dxfattribs={"layer": "KAIN"})
    for p in marker["placements"]:
        points = [(x, width - y) for x, y in p["points"]]
        if points[0] == points[-1]:
            points = points[:-1]
        msp.add_lwpolyline(points, close=True, dxfattribs={"layer": "POTONG"})
        x, y = _label_point(points)
        text = msp.add_text(p["piece_id"], height=_label_height(points, p["piece_id"]),
                            dxfattribs={"layer": "LABEL"})
        text.set_placement((x, y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue()


def tile_grid(marker: dict, paper: str = "A4") -> tuple[int, int, float, float]:
    """(kolom, baris, lebar ubin mm, tinggi ubin mm). Kolom searah panjang kain."""
    if paper not in PAPERS:
        raise ValueError(f"Kertas harus salah satu dari {list(PAPERS)}")
    page_w, page_h = PAPERS[paper]
    tile_w = round(page_w / mm) - 2 * MARGIN_MM
    tile_h = round(page_h / mm) - 2 * MARGIN_MM
    return (math.ceil(marker["length_mm"] / tile_w),
            math.ceil(marker["fabric_width_mm"] / tile_h), tile_w, tile_h)


def _cover(c, marker, paper, cols, rows, page_h, title):
    """Halaman 1: petunjuk, kotak kalibrasi, dan denah susunan ubin."""
    top = page_h / mm
    c.setFont("Helvetica-Bold", 14)
    c.drawString(15 * mm, (top - 15) * mm, "Marker skala 1:1")
    c.setFont("Helvetica", 10)
    lines = [
        title,
        f"Panjang {marker['length_mm']:.1f} mm, lebar kain {marker['fabric_width_mm']:.0f} mm",
        f"{len(marker['placements'])} potongan, {cols} kolom x {rows} baris = {cols * rows} lembar {paper}",
        "Cetak dengan skala 100% (Actual size), bukan Fit to page.",
        "Ukur kotak di bawah: harus tepat 10 x 10 cm.",
        "Potong tiap lembar pada garis bingkai, lalu tempel tepi ke tepi.",
    ]
    for i, line in enumerate(lines):
        c.drawString(15 * mm, (top - 23 - 6 * i) * mm, line)
    c.rect(15 * mm, 20 * mm, CALIBRATION_MM * mm, CALIBRATION_MM * mm)
    c.drawCentredString(65 * mm, 70 * mm, "10 cm x 10 cm")

    cell = min(140 / cols, 90 / rows)  # denah dalam mm
    c.setFont("Helvetica", min(7, cell * 1.4))
    for col in range(cols):  # nomor kolom di atas denah
        c.drawCentredString((135 + (col + 0.5) * cell) * mm, (21 + rows * cell) * mm, str(col + 1))
    for r in range(rows):  # nomor baris di kiri denah
        c.drawRightString(134 * mm, (20 + (rows - r - 0.5) * cell - 1) * mm, str(r + 1))
    for r in range(rows):
        for col in range(cols):
            x, y = 135 + col * cell, 20 + (rows - 1 - r) * cell
            c.rect(x * mm, y * mm, cell * mm, cell * mm)


def export_pdf(marker: dict, paper: str = "A4", title: str = "Marker") -> bytes:
    _check(marker)
    cols, rows, tile_w, tile_h = tile_grid(marker, paper)
    page = PAPERS[paper]
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=page, pageCompression=1)
    _cover(c, marker, paper, cols, rows, page[1], title)
    c.showPage()

    shapes = [(p, Polygon(p["points"])) for p in marker["placements"]]
    for r in range(rows):
        for col in range(cols):
            x0, y0 = col * tile_w, r * tile_h

            def pt(x, y):  # koordinat marker ke koordinat halaman
                return (MARGIN_MM + x - x0) * mm, (MARGIN_MM + tile_h - (y - y0)) * mm

            c.saveState()
            clip = c.beginPath()
            clip.rect(MARGIN_MM * mm, MARGIN_MM * mm, tile_w * mm, tile_h * mm)
            c.clipPath(clip, stroke=0)
            c.setLineWidth(0.3 * mm)
            left, top = pt(0, 0)
            right, bottom = pt(marker["length_mm"], marker["fabric_width_mm"])
            c.rect(left, bottom, right - left, top - bottom)  # tepi kain
            for p, shape in shapes:
                minx, miny, maxx, maxy = shape.bounds
                if maxx < x0 or minx > x0 + tile_w or maxy < y0 or miny > y0 + tile_h:
                    continue
                path = c.beginPath()
                path.moveTo(*pt(*p["points"][0]))
                for point in p["points"][1:]:
                    path.lineTo(*pt(*point))
                path.close()
                c.drawPath(path)
                size = _label_height(p["points"], p["piece_id"])
                x, y = _label_point(p["points"])
                c.setFont("Helvetica", size * mm)
                c.drawCentredString(*pt(x, y + size * 0.35), p["piece_id"])
            c.restoreState()

            c.setDash(2, 2)
            c.rect(MARGIN_MM * mm, MARGIN_MM * mm, tile_w * mm, tile_h * mm)  # garis potong
            c.setDash()
            c.setFont("Helvetica", 8)
            c.drawString(MARGIN_MM * mm, 4 * mm,
                        f"{title} | Baris {r + 1} dari {rows}, kolom {col + 1} dari {cols}")
            c.showPage()
    c.save()
    return buffer.getvalue()


def export_marker(
    marker: dict, out_dir: str | Path, name: str, paper: str = "A4", note: str = ""
) -> dict[str, Path]:
    """Menulis ketiga format dan mengembalikan lokasinya."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("Nama file hanya boleh huruf, angka, _ dan -")
    contents = {
        "svg": export_svg(marker).encode(),
        "pdf": export_pdf(marker, paper, f"{name} {note}".strip()),
        "dxf": export_dxf(marker).encode(),
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {}
    for ext, data in contents.items():
        paths[ext] = out / f"{name}.{ext}"
        paths[ext].write_bytes(data)
    return paths