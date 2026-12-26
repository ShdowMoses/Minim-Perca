"""Tool run_nesting dan get_nesting_result (FR-07). API hanya mengantrekan; worker yang menghitung.

Tabel lays belum ada, jadi style dan ratio diberikan langsung. Setelah tabel siap,
executor cukup mengambil keduanya dari lay_id.
"""
import re
import time
import uuid

from celery import Celery

from app.config import settings
from app.tools.get_pattern_set import get_pattern_set
from app.tools.pattern_adapter import to_nesting_pieces

EDGE_MARGIN_MM = 10  # jarak dari tepi kain, sama di kiri dan kanan
TASK_NAME = "nesting.run"  # harus sama dengan worker/app/tasks.py

celery_app = Celery("nesting", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(result_expires=86400, redis_socket_connect_timeout=3)


def run_nesting(
    lay_id: str,
    style: str,
    ratio: dict[str, int],
    fabric_width_cm: float,
    max_marker_len_m: float,
    rotations: tuple[int, ...] = (0, 180),
    spacing_mm: float = 2,
    time_limit_s: int = 60,
) -> str:
    """Mengantrekan satu hamparan dan langsung mengembalikan job_id."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", lay_id):
        raise ValueError("lay_id hanya boleh huruf, angka, _ dan -, maksimal 50 karakter")
    if sorted(rotations) != [0, 180]:
        raise ValueError("Rotasi hanya 0 dan 180 derajat (BR-03)")
    if not 50 <= fabric_width_cm <= 320:
        raise ValueError("Lebar kain harus 50-320 cm")
    if not 1 <= time_limit_s <= 300:
        raise ValueError("Batas waktu harus 1-300 detik")
    if max_marker_len_m <= 0 or not 0 <= spacing_mm <= 50:
        raise ValueError("Panjang meja atau jarak antarpotongan tidak valid")
    if any(not isinstance(n, int) or n < 0 for n in ratio.values()):
        raise ValueError("Rasio harus bilangan bulat 0 atau lebih")
    sets = {size: n for size, n in ratio.items() if n > 0}
    if not sets:
        raise ValueError("Rasio ukuran kosong")

    pieces = to_nesting_pieces(get_pattern_set(style, list(sets)).pieces, sets)
    usable_mm = fabric_width_cm * 10 - 2 * EDGE_MARGIN_MM
    for piece in pieces:
        ys = [y for _, y in piece["points"]]
        if max(ys) - min(ys) > usable_mm:
            raise ValueError(f"Potongan {piece['piece_id']} lebih lebar dari kain")

    job_id = f"{lay_id}-{uuid.uuid4().hex[:8]}"
    payload = {
        "job_id": job_id,
        "fabric_width_mm": fabric_width_cm * 10,
        "max_marker_length_mm": max_marker_len_m * 1000,
        "spacing_mm": spacing_mm,
        "edge_margin_mm": EDGE_MARGIN_MM,
        "time_limit_s": time_limit_s,
        "pieces": pieces,
    }
    # Catat dulu, supaya job_id yang tidak dikenal bisa dibedakan dari yang masih antre.
    celery_app.backend.store_result(job_id, {"time_limit_s": time_limit_s}, "QUEUED")
    celery_app.send_task(TASK_NAME, args=[payload], task_id=job_id)
    return job_id


def marker_svg(marker: dict) -> str:
    """Gambar marker ukuran asli (mm). Sumbu x = panjang kain."""
    length, width = marker["length_mm"], marker["fabric_width_mm"]
    shapes = "".join(
        '<polygon points="{}" fill="none" stroke="black" stroke-width="2"/>'.format(
            " ".join(f"{x},{y}" for x, y in p["points"]))
        for p in marker["placements"]
    )
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{length}mm" height="{width}mm" '
            f'viewBox="0 0 {length} {width}">{shapes}</svg>')


def get_nesting_result(job_id: str) -> dict:
    """status: queued, running, done, failed, atau not_found.

    progress dihitung dari waktu berjalan, karena Sparrow tidak melaporkan kemajuan.
    """
    task = celery_app.AsyncResult(job_id)
    state, info = task.state, task.info
    out = {"job_id": job_id, "progress": 0}

    if state == "PENDING":
        return {**out, "status": "not_found"}
    if state in ("QUEUED", "RETRY"):
        return {**out, "status": "queued"}
    if state == "STARTED":
        elapsed = time.time() - info["started_at"]
        return {**out, "status": "running",
                "progress": min(95, max(0, int(100 * elapsed / info["time_limit_s"])))}
    if state != "SUCCESS":
        return {**out, "status": "failed", "error": "WORKER_ERROR"}
    if info["status"] == "failed":
        return {**out, **info}
    marker = info["marker"]
    return {**out, "status": "done", "progress": 100,
            "marker": {**marker, "svg": marker_svg(marker)}}