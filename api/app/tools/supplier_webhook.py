"""Webhook bertanda tangan ke pemasok (FR-12, NFR-03)."""
import hashlib
import hmac
import json
import time
import urllib.request

from app.config import settings

MAX_AGE_S = 300


class SupplierUnavailable(ConnectionError):
    """Pemasok tidak merespons. Aman diulang karena memakai Idempotency-Key yang sama."""


def sign(body: bytes, timestamp: str) -> str:
    key = settings.supplier_webhook_secret.encode()
    return hmac.new(key, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def signed_headers(body: bytes, po_id: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    return {"Content-Type": "application/json", "Idempotency-Key": po_id,
            "X-Timestamp": timestamp, "X-Signature": sign(body, timestamp)}


def is_valid(body: bytes, timestamp: str, signature: str) -> bool:
    """Tanda tangan cocok dan belum kedaluwarsa, supaya kiriman lama tidak bisa diputar ulang."""
    if len(timestamp) > 12 or not timestamp.isascii() or not timestamp.isdigit() or abs(time.time() - int(timestamp)) > MAX_AGE_S:
        return False
    return hmac.compare_digest(sign(body, timestamp).encode(), signature.encode())


def post(body: bytes, headers: dict[str, str]) -> dict:
    request = urllib.request.Request(settings.supplier_webhook_url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # jangan lewat proxy
    with opener.open(request, timeout=10) as response:
        return json.loads(response.read(65536))
