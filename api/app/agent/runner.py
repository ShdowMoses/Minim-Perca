"""Menjalankan graf di latar belakang dan merangkum keadaannya untuk web.

Keadaan run dibaca dari checkpoint. Kalau server restart di tengah jalan, run dilanjutkan
otomatis saat web menanyakan statusnya lagi.
"""
import logging
import threading
import uuid

from kombu.exceptions import OperationalError as BrokerError
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from redis.exceptions import RedisError

from app.agent.graph import first_input, get_graph, get_llm, pending_calls
from app.agent.tools import TOOLS, NestingUnavailable
from app.auth.dependencies import Owner
from app.db import approvals, purchasing
from app.tools import nesting_queue
from app.tools.purchase_order import SupplierUnavailable

log = logging.getLogger(__name__)
MAX_ACTIVE = 4  # batas run bersamaan per proses
GATE = {"marker": ("G1", "lock_marker"), "po": ("G2", "send_purchase_order")}

_lock = threading.Lock()
_active: set[str] = set()
_errors: dict[str, str] = {}


class PriceRequired(Exception):
    pass


class Busy(Exception):
    pass


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": 80}


def _explain(e: Exception) -> str:
    if isinstance(e, (RedisError, BrokerError)):
        return "Antrean nesting tidak bisa dihubungi. Periksa Redis"
    if isinstance(e, NestingUnavailable):
        return "Worker nesting tidak merespons. Periksa worker, lalu coba lagi"
    if isinstance(e, SupplierUnavailable):
        return f"{e}. Pesanan belum terkirim, coba lagi"
    if isinstance(e, GraphRecursionError):
        return "Agen terlalu lama berputar tanpa hasil. Mulai ulang dari pesanan"
    if "RESOURCE_EXHAUSTED" in str(e) or "429" in str(e):
        return "Kuota Gemini habis. Tunggu sebentar, lalu coba lagi"
    return "Agen berhenti karena kesalahan. Coba lagi"


def _work(run_id: str, payload) -> None:
    try:
        get_graph().invoke(payload, _config(run_id))
    except Exception as e:
        log.error("Run %s gagal (%s)", run_id, type(e).__name__)
        _errors[run_id] = _explain(e)
    finally:
        with _lock:
            _active.discard(run_id)


def _launch(run_id: str, payload, *, automatic: bool = False, owner: Owner | None = None) -> None:
    with _lock:
        # Polling bisa membaca snapshot tepat sebelum thread gagal.
        # Hanya retry eksplisit yang boleh menghapus kegagalan tersebut.
        if run_id in _active or (automatic and run_id in _errors):
            return  # sedang berjalan; kalau masih perlu, dilanjutkan lewat get_run
        if len(_active) >= MAX_ACTIVE:
            raise Busy("Agen sedang mengerjakan pesanan lain. Coba lagi sebentar")
        _active.add(run_id)
        _errors.pop(run_id, None)
    try:
        if owner is not None:
            approvals.register_run(run_id, owner)
        threading.Thread(target=_work, args=(run_id, payload), daemon=True).start()
    except Exception:
        with _lock:
            _active.discard(run_id)
        raise


def start(order: dict, params: dict, owner: Owner) -> str:
    get_llm()  # gagal cepat kalau kunci Gemini belum diisi
    suppliers = purchasing.find_suppliers(order["fabric_type"], order["fabric_width_cm"])
    price = suppliers[0]["price_per_m"] if suppliers else params["price_per_m"]
    if price is None:
        raise PriceRequired
    run_id = str(uuid.uuid4())
    _launch(run_id, first_input(order, {**params, "price_per_m": price}), owner=owner)
    return run_id


def _snapshot(run_id: str):
    snap = get_graph().get_state(_config(run_id))
    if not snap.values and run_id not in _active:
        raise approvals.NotFound("Run tidak ditemukan")
    return snap


def decide(approval_id: str, approve: bool, note: str | None, owner: Owner) -> str:
    row = approvals.decide(approval_id, approve, owner, note)
    try:
        _launch(row.run_id, Command(resume=True))
    except Busy:
        pass  # keputusan sudah tersimpan, dilanjutkan saat get_run berikutnya
    return row.run_id


def retry(run_id: str, *, automatic: bool = False) -> None:
    snap = _snapshot(run_id)
    if snap.next:
        _launch(run_id, Command(resume=True) if snap.interrupts else None, automatic=automatic)


def get_marker(run_id: str, marker_id: str) -> dict:
    marker = (_snapshot(run_id).values.get("markers") or {}).get(marker_id)
    if marker is None:
        raise approvals.NotFound("Marker tidak ditemukan")
    return marker


def _gate(a: approvals.Approval | None) -> dict | None:
    return a and {"approval_id": a.id, "gate": GATE[a.kind][0], "tool": GATE[a.kind][1],
                  "target_id": a.target_id, "payload_hash": a.payload_hash, "status": a.status}


def _progress(waiting: list[str]) -> int | None:
    if not waiting:
        return None
    try:
        return round(sum(nesting_queue.get_nesting_result(j)["progress"] for j in waiting) / len(waiting))
    except Exception:  # hanya hiasan, jangan sampai menggagalkan status
        return None


def get_run(run_id: str) -> dict:
    snap = _snapshot(run_id)
    v, messages = snap.values, snap.values.get("messages") or []
    request = snap.interrupts[0].value if snap.interrupts else None
    batch = approvals.get_batch(request["batch_id"]) if request else []
    waiting = bool(batch) and all(a.status == "pending" for a in batch)

    if waiting:
        status = "waiting_approval"
    elif run_id in _errors:
        status = "failed"
    elif snap.next or run_id in _active:
        status = "running"
        try:
            if run_id not in _active:
                retry(run_id, automatic=True)
        except Busy:
            pass
    else:
        status = "done" if v.get("locked") else "stopped"  # stopped = agen menyerah, lihat message

    steps = list(v.get("steps") or [])
    if status in ("running", "waiting_approval"):
        calls = pending_calls(messages)
        name = calls[0]["name"] if calls else None
        steps.append({"tool": name or "llm",
                      "text": TOOLS[name].label if name in TOOLS else "Agen merencanakan langkah",
                      "status": "menunggu" if waiting else "jalan",
                      "input": calls[0]["args"] if calls else {}, "output": None, "duration_ms": None})

    gates = {a.target_id: a for a in batch}
    markers = v.get("markers") or {}
    options = [{
        "id": o["id"], "title": o["title"], "target_id": o["target_id"], "error": o["error"],
        "efficiency_pct": o["efficiency_pct"], "cost": o["cost"],
        "lays": [{"ratio": l["ratio"], "layers": l["layers"],
                  "marker": {"marker_id": l["job_id"], "length_mm": markers[l["job_id"]]["length_mm"],
                             "efficiency_pct": markers[l["job_id"]]["efficiency_pct"]}
                  if l["job_id"] in markers else None} for l in o["lays"]],
        "approval": _gate(gates.get(o["target_id"])),
    } for o in v.get("options") or []]

    order, po = v.get("order"), purchasing.get_po(v["po_id"]) if v.get("po_id") else None
    if po:
        po = {"po_id": po.pop("id"), **po, "approval": _gate(gates.get(v["po_id"]))}

    final = messages[-1] if messages else None
    return {
        "run_id": run_id,
        "status": status,
        "error": _errors.get(run_id) if status == "failed" else None,
        "gate": GATE[batch[0].kind][0] if waiting else None,
        "progress": _progress(v.get("waiting")) if status == "running" else None,
        "recommended": request["recommended"] if request else None,
        "summary": request["summary"] if request else None,
        "message": final.text if status in ("done", "stopped") and isinstance(final, AIMessage) else None,
        "order": order,
        "params": v.get("params"),
        "options": options,
        "locked": v.get("locked"),
        "suppliers": purchasing.find_suppliers(order["fabric_type"], order["fabric_width_cm"])
        if v.get("locked") else [],
        "purchase_order": po,
        "steps": steps,
    }
