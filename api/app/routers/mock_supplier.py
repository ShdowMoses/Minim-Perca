"""Pemasok tiruan untuk demo. Tidak ada pesanan yang dikirim ke toko sungguhan."""
import hashlib

from fastapi import APIRouter, Header, HTTPException, Request

from app.config import settings
from app.tools.supplier_webhook import is_valid

router = APIRouter(prefix="/mock-supplier", tags=["pemasok tiruan"])


@router.post("/orders")
async def receive_order(request: Request, x_timestamp: str = Header(""), x_signature: str = Header(""),
                        idempotency_key: str = Header("")) -> dict:
    """Menerima PO hanya kalau tanda tangannya sah. Kiriman ulang mendapat nomor yang sama."""
    if not settings.local_agent_enabled():
        raise HTTPException(404, "Pemasok demo tidak aktif")
    if not is_valid(await request.body(), x_timestamp, x_signature):
        raise HTTPException(401, "Tanda tangan webhook tidak sah")
    return {"received": True, "reference": "SO-" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:8].upper()}
