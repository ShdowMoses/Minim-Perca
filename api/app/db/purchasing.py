"""Tabel suppliers, purchase_orders, dan locked_markers. Harga hanya boleh dari sini (BR-07)."""
import re
import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text, event, func, select, update
from sqlalchemy.orm import Mapped, mapped_column

from app.db.approvals import Base, now, session


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[str] = mapped_column(String(60), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    fabric_type: Mapped[str] = mapped_column(String(80))
    width_cm: Mapped[float]
    price_per_m: Mapped[int]
    is_regular: Mapped[bool]
    active: Mapped[bool] = mapped_column(default=True)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    version: Mapped[int]
    supplier_id: Mapped[str] = mapped_column(String(60))
    supplier_name: Mapped[str] = mapped_column(String(120))
    fabric_type: Mapped[str] = mapped_column(String(200))
    width_cm: Mapped[float]
    meters: Mapped[int]
    price_per_m: Mapped[int]
    total_rp: Mapped[int]
    needed_by: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # approved, rejected, sent
    supplier_ref: Mapped[str | None] = mapped_column(String(80))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LockedMarker(Base):
    __tablename__ = "locked_markers"

    token: Mapped[str] = mapped_column(String(32), primary_key=True)  # kunci tautan cetak
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    approval_id: Mapped[str] = mapped_column(String(36))
    title: Mapped[str] = mapped_column(String(200))
    marker: Mapped[dict] = mapped_column(JSON)
    locked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# Data contoh sintetis, bukan pemasok sungguhan.
_FABRICS = {"Combed 30s": 45000, "Combed 24s": 48000, "Katun drill": 42000, "Katun poplin": 36000}
_SHOPS = (("a", "Toko Kain Contoh A", 0, True), ("b", "Toko Kain Contoh B", -1500, False),
          ("c", "Toko Kain Contoh C", 1500, False))


@event.listens_for(Supplier.__table__, "after_create")
def _seed(table, connection, **_):
    connection.execute(table.insert(), [
        {"id": f"sup-{code}-{fabric.lower().replace(' ', '')}-{width}", "name": name, "fabric_type": fabric,
         "width_cm": width, "price_per_m": price + diff, "is_regular": regular, "active": True}
        for fabric, price in _FABRICS.items() for width in (115, 150, 160, 180)
        for code, name, diff, regular in _SHOPS])


def _words(fabric: str) -> set[str]:
    text = re.sub(r"(\d+)\s*s\b", r"\1s", fabric.lower())
    return set(re.findall(r"[a-z0-9]+", text)) - {"katun", "cotton", "kain"}


def find_suppliers(fabric_type: str, width_cm: float) -> list[dict]:
    """Pemasok yang bahannya disebut di pesanan dan lebarnya sama. Langganan dulu, lalu termurah."""
    with session() as s:
        rows = s.scalars(select(Supplier).where(Supplier.active, Supplier.width_cm == width_cm)
                         .order_by(Supplier.is_regular.desc(), Supplier.price_per_m, Supplier.id))
        wanted = _words(fabric_type)
        return [{"id": r.id, "name": r.name, "fabric_type": r.fabric_type, "width_cm": r.width_cm,
                 "price_per_m": r.price_per_m, "is_regular": r.is_regular}
                for r in rows if _words(r.fabric_type) <= wanted]


PO_FIELDS = ("id", "supplier_id", "supplier_name", "fabric_type", "width_cm", "meters", "price_per_m",
             "total_rp", "needed_by", "message")


def create_po(run_id: str, build) -> dict:
    """build(po_id) mengembalikan isi PO. Draf baru = versi baru, draf lama tetap tersimpan."""
    with session() as s, s.begin():
        version = 1 + s.scalar(select(func.count()).where(PurchaseOrder.run_id == run_id))
        po_id = f"po-{run_id[:8]}-v{version}"
        s.add(PurchaseOrder(id=po_id, run_id=run_id, version=version, created_at=now(), **build(po_id)))
    return get_po(po_id)


def get_po(po_id: str) -> dict | None:
    with session() as s:
        row = s.get(PurchaseOrder, po_id)
        return row and {**{f: getattr(row, f) for f in PO_FIELDS}, "version": row.version,
                        "status": row.status, "supplier_ref": row.supplier_ref}


def set_po_status(po_id: str, status: str, supplier_ref: str | None = None) -> None:
    values = {"status": status}
    if status == "sent":
        values |= {"supplier_ref": supplier_ref, "sent_at": now()}
    with session() as s, s.begin():
        s.execute(update(PurchaseOrder).where(PurchaseOrder.id == po_id).values(**values))


def save_locked_marker(run_id: str, approval_id: str, position: int, title: str, marker: dict) -> str:
    """Mengembalikan token tautan cetak. Aman diulang dengan persetujuan yang sama."""
    token = uuid.uuid5(uuid.UUID(approval_id), str(position)).hex
    with session() as s, s.begin():
        if s.get(LockedMarker, token) is None:
            s.add(LockedMarker(token=token, run_id=run_id, approval_id=approval_id, title=title[:200],
                               marker=marker, locked_at=now()))
    return token


def get_locked_marker(token: str) -> tuple[str, dict] | None:
    with session() as s:
        row = s.get(LockedMarker, token)
        return row and (row.title, row.marker)
