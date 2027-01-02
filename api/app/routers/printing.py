"""Tautan cetak untuk tukang potong. Token baru ada setelah marker disetujui dan dikunci (FR-09, FR-10)."""
import re
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, HTTPException, Response

from app.config import settings
from app.db import purchasing
from app.db.approvals import NotFound
from app.tools.marker_export import export_dxf, export_pdf, export_svg

router = APIRouter(prefix="/print", tags=["cetak"])
MEDIA = {"pdf": "application/pdf", "svg": "image/svg+xml", "dxf": "application/dxf"}


@lru_cache(maxsize=16)
def _render(token: str, ext: str, paper: str) -> tuple[str, bytes]:
    found = purchasing.get_locked_marker(token)
    if found is None:
        raise NotFound
    title, marker = found
    if ext == "pdf":
        data = export_pdf(marker, paper, title)
    else:
        data = (export_svg if ext == "svg" else export_dxf)(marker).encode()
    return re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()[:80] or "marker", data


@router.get("/{token}.{ext}")
def print_marker(token: str, ext: Literal["pdf", "svg", "dxf"],
                 paper: Literal["A4", "A3", "A0"] = "A4") -> Response:
    """Unduh marker skala 1:1. paper hanya berlaku untuk PDF; A0 untuk plotter."""
    if not settings.local_agent_enabled():
        raise HTTPException(404, "Tautan cetak tidak ditemukan")
    try:
        name, data = _render(token, ext, paper if ext == "pdf" else "A4")
    except NotFound:
        raise HTTPException(404, "Tautan cetak tidak ditemukan. Marker harus disetujui dulu")
    kind = "attachment" if ext == "dxf" else "inline"
    return Response(data, media_type=MEDIA[ext],
                    headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                             "Content-Disposition": f'{kind}; filename="{name}.{ext}"'})
