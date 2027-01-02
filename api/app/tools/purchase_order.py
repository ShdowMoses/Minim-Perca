"""draft_purchase_order dan send_purchase_order (FR-11, FR-12). Tidak memakai LLM."""
import json
import math
import urllib.error
from datetime import date, timedelta
from decimal import Decimal

from app.db import purchasing
from app.tools import supplier_webhook
from app.tools.supplier_webhook import SupplierUnavailable

MAX_METERS = 10_000
SEWING_DAYS = 14  # kain sebaiknya tiba dua minggu sebelum tenggat pesanan
BULAN = ("Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
         "Oktober", "November", "Desember")


def _rupiah(n: int) -> str:
    return f"Rp{n:,}".replace(",", ".")


def draft_purchase_order(run_id: str, order: dict, fabric_m: str, supplier_id: str,
                         meters: int | None, needed_by: date | None, today: date) -> dict:
    """Menyusun draf PO. Meter, harga, dan total dihitung di sini, bukan oleh LLM."""
    supplier = next((s for s in purchasing.find_suppliers(order["fabric_type"], order["fabric_width_cm"])
                     if s["id"] == supplier_id), None)
    if supplier is None:
        raise ValueError(f"Pemasok {supplier_id} tidak menjual kain ini. Pilih dari list_suppliers")
    required = math.ceil(Decimal(fabric_m))
    meters = required if meters is None else meters
    if not 1 <= meters <= MAX_METERS:
        raise ValueError(f"Jumlah harus 1-{MAX_METERS} meter")

    deadline = date.fromisoformat(order["needed_by"])
    if needed_by is None:
        needed_by = min(max(deadline - timedelta(days=SEWING_DAYS), today + timedelta(days=1)), deadline)
    if not today <= needed_by <= deadline:
        raise ValueError(f"Kain harus tiba antara {today} dan tenggat pesanan {deadline}")

    price, total = supplier["price_per_m"], meters * supplier["price_per_m"]

    def build(po_id: str) -> dict:
        return {
            "supplier_id": supplier["id"], "supplier_name": supplier["name"],
            "fabric_type": order["fabric_type"], "width_cm": order["fabric_width_cm"],
            "meters": meters, "price_per_m": price, "total_rp": total, "needed_by": needed_by.isoformat(),
            "message": "\n".join((
                f"Halo {supplier['name']}, kami mau pesan kain:",
                f"- {order['fabric_type']}, lebar {order['fabric_width_cm']:g} cm",
                f"- {meters} meter x {_rupiah(price)} = {_rupiah(total)}",
                f"- Tiba paling lambat {needed_by.day} {BULAN[needed_by.month - 1]} {needed_by.year}",
                f"No. pesanan: {po_id}",
                "Mohon konfirmasi stok dan lebar kainnya. Terima kasih.",
            )),
        }

    po = purchasing.create_po(run_id, build)
    return {**po, "required_m": required}


def send_purchase_order(po_id: str) -> dict:
    """Kirim PO lewat webhook bertanda tangan. Panggil hanya lewat eksekutor agen (gerbang G2)."""
    po = purchasing.get_po(po_id)
    if po["status"] == "sent":
        return po
    body = json.dumps({f: po[f] for f in purchasing.PO_FIELDS}, ensure_ascii=False).encode()
    try:
        answer = supplier_webhook.post(body, supplier_webhook.signed_headers(body, po_id))
    except urllib.error.HTTPError as e:
        if e.code < 500:
            raise ValueError(f"Pemasok menolak pesanan (kode {e.code})") from e
        raise SupplierUnavailable("Pemasok sedang bermasalah") from e
    except (OSError, ValueError) as e:
        raise SupplierUnavailable("Pemasok tidak merespons") from e
    purchasing.set_po_status(po_id, "sent", str(answer.get("reference", ""))[:80] or None)
    return purchasing.get_po(po_id)
