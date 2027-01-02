"""Tabel approvals dan audit_log (FR-16), beserta aturan BR-01 dan BR-02.

Keputusan pemilik hanya dibaca dari tabel ini, tidak pernah dari jawaban LLM.
"""
import hashlib
import json
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from threading import Lock

from sqlalchemy import DateTime, String, Text, case, create_engine, inspect, select, text, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.auth.dependencies import Owner
from app.config import settings

SQLITE_FILE = Path(__file__).resolve().parents[2] / "agent.db"


def once(fn):
    """lru_cache saja bisa menjalankan fn dua kali kalau dua thread memanggilnya bersamaan."""
    cached, lock = lru_cache(fn), Lock()

    def wrapper():
        with lock:
            return cached()

    wrapper.cache_clear = cached.cache_clear
    return wrapper


class Base(DeclarativeBase):
    pass


class RunOwner(Base):
    """Ikatan permanen per run, terpisah dari input klien dan state LLM."""
    __tablename__ = "run_owners"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    subject: Mapped[str] = mapped_column(String(36))
    workshop: Mapped[str] = mapped_column(String(36))


def register_run(run_id: str, owner: Owner) -> None:
    with session() as s, s.begin():
        s.add(RunOwner(run_id=run_id, subject=str(owner.subject), workshop=str(owner.workshop)))


def _owned(owner: Owner):
    return select(RunOwner.run_id).where(
        RunOwner.subject == str(owner.subject), RunOwner.workshop == str(owner.workshop))


def require_run(run_id: str, owner: Owner) -> None:
    with session() as s:
        if not s.scalar(_owned(owner).where(RunOwner.run_id == run_id)):
            raise NotFound("Run tidak ditemukan")


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(36), index=True)  # satu permintaan = beberapa opsi
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # marker, po, listing
    target_id: Mapped[str] = mapped_column(String(80))
    payload_hash: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # approved, rejected, superseded
    note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_call: Mapped[str | None] = mapped_column(String(80))  # panggilan tool yang memakainya
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    event: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(80))
    approval_id: Mapped[str | None] = mapped_column(String(80))
    detail: Mapped[str] = mapped_column(Text)


class NotFound(Exception):
    """Bukan LookupError, supaya KeyError dari bug tidak tersamar menjadi 404."""


class AlreadyDecided(Exception):
    pass


@once
def _engine():
    if not settings.local_agent_enabled():
        raise RuntimeError("Penyimpanan demo tidak aktif")
    engine = create_engine(f"sqlite:///{SQLITE_FILE}", connect_args={"timeout": 15})
    Base.metadata.create_all(engine)
    # create_all tidak menambah kolom ke tabel yang sudah terlanjur ada.
    if "consumed_call" not in {c["name"] for c in inspect(engine).get_columns("approvals")}:
        with engine.begin() as c:
            c.execute(text("ALTER TABLE approvals ADD COLUMN consumed_call VARCHAR(80)"))
    return engine


def session() -> Session:
    return Session(_engine(), expire_on_commit=False)


def now() -> datetime:
    return datetime.now(UTC)


def _log(s: Session, run_id: str, event: str, actor: str, approval_id: str | None, detail: str) -> None:
    s.add(AuditLog(at=now(), run_id=run_id, event=event, actor=actor,
                   approval_id=approval_id and approval_id[:80], detail=detail))


def payload_hash(payload: dict) -> str:
    """SHA-256 dari isi yang dinormalkan. Isi berubah sedikit saja, hash ikut berubah (BR-02)."""
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def create_batch(run_id: str, batch_id: str, kind: str, targets: dict[str, str], summary: str) -> None:
    """Buat satu permintaan persetujuan. targets = {target_id: payload_hash}.

    Aman dipanggil ulang dengan batch_id sama, karena node LangGraph diulang setelah interrupt.
    """
    with session() as s, s.begin():
        if s.scalar(select(Approval.id).where(Approval.batch_id == batch_id).limit(1)):
            return
        s.execute(update(Approval)
                  .where(Approval.run_id == run_id, Approval.kind == kind, Approval.status == "pending")
                  .values(status="superseded"))
        for target_id, digest in targets.items():
            s.add(Approval(id=str(uuid.uuid4()), batch_id=batch_id, run_id=run_id, kind=kind,
                           target_id=target_id, payload_hash=digest, summary=summary, created_at=now()))
        _log(s, run_id, "REQUESTED", "agen", None, f"{kind}: {', '.join(targets)}")


def get_batch(batch_id: str) -> list[Approval]:
    with session() as s:
        return list(s.scalars(select(Approval).where(Approval.batch_id == batch_id)
                              .order_by(Approval.target_id)))


def decision(batch_id: str) -> Approval | None:
    """Baris yang dipilih pemilik, atau None kalau belum diputuskan."""
    return next((a for a in get_batch(batch_id) if a.status in ("approved", "rejected")), None)

def approved_target(approval_id: str, run_id: str) -> str | None:
    """Target yang benar-benar disetujui pemilik dan belum dipakai."""
    with session() as s:
        return s.scalar(select(Approval.target_id).where(
            Approval.id == approval_id, Approval.run_id == run_id, Approval.status == "approved",
            Approval.consumed_at.is_(None)))
        
def rejected_targets(run_id: str) -> set[str]:
    with session() as s:
        return set(s.scalars(select(Approval.target_id)
                             .where(Approval.run_id == run_id, Approval.status == "rejected")))


def decide(approval_id: str, approve: bool, owner: Owner, note: str | None = None) -> Approval:
    """Setujui atau tolak satu opsi. Opsi lain dalam permintaan yang sama otomatis gugur.

    Satu UPDATE untuk seluruh batch, jadi dua klik bersamaan hanya dimenangkan satu.
    """
    actor = str(owner.subject)
    status = "approved" if approve else "rejected"
    with session() as s, s.begin():
        row = s.scalar(select(Approval).where(
            Approval.id == approval_id, Approval.run_id.in_(_owned(owner))))
        if row is None:
            raise NotFound("Persetujuan tidak ditemukan")
        changed = s.execute(
            update(Approval)
            .where(Approval.run_id == row.run_id, Approval.batch_id == row.batch_id,
                   Approval.status == "pending")
            .values(status=case((Approval.id == approval_id, status), else_="superseded"),
                    decided_by=actor, decided_at=now(), note=note)
            .execution_options(synchronize_session=False)
        ).rowcount
        if not changed:
            raise AlreadyDecided("Permintaan ini sudah diputuskan atau sudah diganti")
        s.refresh(row)
        _log(s, row.run_id, status.upper(), actor, approval_id,
             f"{row.target_id} hash={row.payload_hash[:12]} {note or ''}".strip())
        return row


def consume(approval_id: str, run_id: str, kind: str, target_id: str, digest: str, call_id: str) -> str | None:
    """Pakai persetujuan satu kali. Mengembalikan None kalau sah, atau kode alasan penolakan.

    Panggilan tool yang SAMA boleh mengulang, misalnya setelah koneksi putus atau server restart.
    """
    with session() as s, s.begin():
        row = s.get(Approval, approval_id)
        if row is None:
            reason = "NOT_FOUND"
        elif row.run_id != run_id:
            reason = "NOT_FOUND"
        elif (row.kind, row.target_id) != (kind, target_id):
            reason = "WRONG_TARGET"
        elif row.consumed_at and row.consumed_call != call_id:
            reason = "ALREADY_USED"
        elif row.status != "approved":
            reason = "NOT_APPROVED"
        elif row.payload_hash != digest:
            reason = "PAYLOAD_CHANGED"
            row.status = "superseded"  # BR-02: isi berubah, persetujuan batal
        elif row.consumed_at:
            reason = None
        else:
            used = s.execute(
                update(Approval)
                .where(Approval.id == approval_id, Approval.status == "approved",
                       Approval.consumed_at.is_(None))
                .values(consumed_at=now(), consumed_call=call_id)
                .execution_options(synchronize_session=False)
            ).rowcount
            reason = None if used == 1 else "ALREADY_USED"
        _log(s, run_id, "APPROVAL_REQUIRED" if reason else "EXECUTED", "eksekutor", approval_id,
             f"{kind} {target_id} {reason or 'sah'}")
        return reason
