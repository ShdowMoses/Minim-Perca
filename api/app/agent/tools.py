"""Tool yang boleh dipanggil agen. LLM hanya memilih tool; semua angka dihitung di sini.

Menambah tool: buat Args dan fungsi run(state, args) -> (hasil untuk LLM, perubahan state),
lalu daftarkan di TOOLS. Aksi kritis cukup diberi gate dan payload, penjaganya sudah otomatis.
"""
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.schemas.order import SizeQty
from app.schemas.plan import LayResult
from app.tools import nesting_queue
from app.tools.calc_fabric_cost import calc_fabric_cost, manual_baseline_m
from app.tools.get_pattern_set import get_pattern_set
from app.tools.plan_lays import plan_lays

STALL_S = 120  # tidak ada kemajuan selama ini = worker dianggap mati
POLL_S = 1.0
DEFAULT_CONSUMPTION_M = {"kaos": 0.65}  # contoh pembanding manual untuk data demo


class ToolError(ValueError):
    """Kesalahan yang bisa diperbaiki agen, misalnya urutan tool keliru."""


class NestingUnavailable(Exception):
    """Worker atau antrean tidak merespons. Run berhenti dan bisa dicoba lagi."""


class Args(BaseModel):
    model_config = ConfigDict(extra="ignore")


class NoArgs(Args):
    pass


class PlanArgs(Args):
    max_marker_len_m: float | None = Field(
        default=None, gt=0, description="Isi hanya kalau pemilik minta marker lebih pendek dari batas meja")
    max_layers: int | None = Field(
        default=None, ge=1, description="Isi hanya kalau pemilik minta lapis lebih sedikit dari batasnya")
    assumed_efficiency: float = Field(
        default=0.8, ge=0.5, le=0.95, description="Turunkan (misalnya 0.7) kalau nesting gagal MARKER_TOO_LONG")


class NestArgs(Args):
    option_ids: list[Literal["A", "B", "C"]] | None = Field(default=None, description="Kosong = semua opsi")
    time_limit_s: int | None = Field(
        default=None, ge=5, le=120, description="Detik per marker. Naikkan kalau pemilik minta lebih hemat kain")


class ApprovalArgs(Args):
    kind: Literal["marker"] = "marker"
    target_id: str = Field(description="target_id opsi yang kamu rekomendasikan")
    summary: str = Field(min_length=1, max_length=800, description=(
        "Alasan rekomendasi untuk pemilik, 1-3 kalimat bahasa sehari-hari. Pakai angka dari tool saja"))


class LockArgs(Args):
    target_id: str
    approval_id: str = Field(description="approval_id yang sudah disetujui pemilik")


@dataclass(frozen=True)
class Tool:
    name: str
    label: str  # ditampilkan di panel jejak agen
    description: str
    args: type[Args]
    run: Callable | None = None
    gate: str | None = None  # jenis persetujuan yang wajib ada
    payload: Callable | None = None  # isi yang di-hash, dihitung ulang saat eksekusi

    def spec(self) -> dict:
        schema = self.args.model_json_schema()
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": schema.get("properties", {}),
                           "required": schema.get("required", [])}}}


# ---------- bantuan ----------

def find_option(state: dict, target_id: str) -> dict:
    for option in state.get("options") or []:
        if option["target_id"] == target_id:
            return option
    known = [o["target_id"] for o in state.get("options") or []]
    raise ToolError(f"target_id {target_id} tidak ada. Yang tersedia: {known}")


def option_payload(state: dict, option: dict) -> dict:
    """Semua yang disetujui pemilik: pesanan, hamparan, letak tiap potongan, dan biaya."""
    return {"order": state["order"], "params": state["params"], "cost": option["cost"],
            "lays": [{"ratio": l["ratio"], "layers": l["layers"], "marker": state["markers"][l["job_id"]]}
                     for l in option["lays"]]}


def ready_options(state: dict) -> list[dict]:
    return [o for o in state.get("options") or [] if o.get("cost")]


def _editable(state: dict) -> None:
    if state.get("locked"):
        raise ToolError("Marker sudah dikunci, rencana tidak bisa diubah")


def _options(state: dict) -> list[dict]:
    _editable(state)
    if not state.get("options"):
        raise ToolError("Belum ada rencana. Panggil plan_lays dulu")
    return [dict(o, lays=[dict(l) for l in o["lays"]]) for o in state["options"]]


# ---------- tool ----------

def _pattern_set(state, args):
    order = state["order"]
    sizes = [s for s, n in order["size_qty"].items() if n]
    pieces = get_pattern_set(order["template_id"], sizes).pieces
    return {"model": order["template_id"], "potongan_per_baju": {
        s: sum(p.qty_per_set for p in pieces if p.size == s) for s in sizes}}, {}


def _plan(state, args: PlanArgs):
    _editable(state)
    order, params = state["order"], state["params"]
    options = plan_lays(
        order["template_id"], SizeQty(**order["size_qty"]), order["fabric_width_cm"],
        # Batas pemilik tidak boleh dilampaui, apa pun permintaan LLM.
        min(args.max_layers or params["max_layers"], params["max_layers"]),
        min(args.max_marker_len_m or params["max_marker_len_m"], params["max_marker_len_m"]),
        args.assumed_efficiency,
    )
    version = state.get("version", 0) + 1
    saved = [{"id": o.id, "target_id": f"v{version}-{o.id}", "title": o.title, "cost": None,
              "efficiency_pct": None, "error": None,
              "lays": [{"ratio": dict(l.ratio), "layers": l.layers, "job_id": None} for l in o.lays]}
             for o in options]
    return {"opsi": [{"id": o.id, "judul": o.title, "jumlah_hamparan": len(o.lays),
                      "hamparan": [{"rasio": l.ratio, "lapis": l.layers,
                                    "perkiraan_panjang_m": l.est_marker_length_m} for l in o.lays]}
                     for o in options]}, {"options": saved, "version": version}


def _nest(state, args: NestArgs):
    options, order, params = _options(state), state["order"], state["params"]
    chosen = [o for o in options if not args.option_ids or o["id"] in args.option_ids]
    if not chosen:
        raise ToolError(f"Opsi {args.option_ids} tidak ada")
    version = state["version"]
    if any(l["job_id"] for o in chosen for l in o["lays"]):
        version += 1  # isi marker berubah, jadi target_id ikut baru
    limit = args.time_limit_s or settings.nesting_time_limit_s
    jobs: dict[str, str] = {}
    for option in chosen:
        option.update(target_id=f"v{version}-{option['id']}", cost=None, efficiency_pct=None, error=None)
        for lay in option["lays"]:
            key = json.dumps(lay["ratio"], sort_keys=True)
            if key not in jobs:  # rasio yang sama cukup dihitung sekali
                jobs[key] = nesting_queue.run_nesting(
                    f"v{version}-{len(jobs) + 1}", order["template_id"], lay["ratio"],
                    order["fabric_width_cm"], params["max_marker_len_m"], time_limit_s=limit)
            lay["job_id"] = jobs[key]
    return ({"jumlah_marker": len(jobs), "detik_per_marker": limit},
            {"options": options, "version": version, "waiting": list(jobs.values())})


def _nest_result(state, args):
    options = _options(state)
    waiting = state.get("waiting") or []
    if not waiting and not state.get("markers"):
        raise ToolError("Belum ada nesting. Panggil run_nesting dulu")
    found, failed, last, changed = {}, {}, {}, time.monotonic()
    while len(found) + len(failed) < len(waiting):
        for job_id in waiting:
            if job_id in found or job_id in failed:
                continue
            r = nesting_queue.get_nesting_result(job_id)
            if r["status"] == "done":
                found[job_id] = {k: v for k, v in r["marker"].items() if k != "svg"}
            elif r["status"] in ("failed", "not_found"):
                failed[job_id] = r.get("error", "JOB_HILANG")
            if last.get(job_id) != r["status"]:
                last[job_id], changed = r["status"], time.monotonic()
        if len(found) + len(failed) < len(waiting):
            if time.monotonic() - changed > STALL_S:
                raise NestingUnavailable("Worker nesting tidak merespons")
            time.sleep(POLL_S)

    markers = {**(state.get("markers") or {}), **found}
    for o in options:
        o["error"] = next((failed[l["job_id"]] for l in o["lays"] if l["job_id"] in failed), o["error"])
    return {"opsi": [
        {"id": o["id"], "target_id": o["target_id"], "gagal": o["error"]} if o["error"] else
        {"id": o["id"], "target_id": o["target_id"], "marker": [
            {"panjang_m": round(markers[l["job_id"]]["length_mm"] / 1000, 2),
             "efisiensi_pct": markers[l["job_id"]]["efficiency_pct"]} for l in o["lays"]]}
        for o in options if all(l["job_id"] for l in o["lays"])
    ]}, {"options": options, "markers": found, "waiting": []}


def _cost(state, args):
    options, order, params = _options(state), state["order"], state["params"]
    markers = state.get("markers") or {}
    per_piece = params["consumption_m_per_piece"] or DEFAULT_CONSUMPTION_M.get(order["template_id"])
    baseline = manual_baseline_m(per_piece, sum(order["size_qty"].values())) if per_piece else None
    rows = []
    for o in options:
        if o["error"] or not all(l["job_id"] in markers for l in o["lays"]):
            continue
        sizes = [(markers[l["job_id"]], l["layers"]) for l in o["lays"]]
        o["cost"] = calc_fabric_cost(
            [LayResult(marker_length_mm=m["length_mm"], layers=n) for m, n in sizes],
            params["price_per_m"], params["end_allowance_cm"], params["buffer_pct"], baseline,
        ).model_dump(mode="json")
        laid = sum(m["length_mm"] * n for m, n in sizes)
        o["efficiency_pct"] = round(sum(m["efficiency_pct"] * m["length_mm"] * n for m, n in sizes) / laid, 2)
        rows.append({"id": o["id"], "target_id": o["target_id"], "jumlah_hamparan": len(o["lays"]),
                     "marker_terpanjang_m": round(max(m["length_mm"] for m, _ in sizes) / 1000, 2),
                     "efisiensi_pct": o["efficiency_pct"], **o["cost"]})
    if not rows:
        raise ToolError("Belum ada opsi dengan hasil nesting lengkap")
    return {"opsi": rows, "catatan": "saved_m negatif berarti lebih boros dari cara manual"}, {"options": options}


def _lock(state, args: LockArgs):
    option = find_option(state, args.target_id)
    locked = {"target_id": option["target_id"], "option_id": option["id"], "approval_id": args.approval_id,
              "marker_ids": list(dict.fromkeys(l["job_id"] for l in option["lays"])),
              "locked_at": datetime.now(UTC).isoformat()}
    return {"terkunci": option["target_id"], "jumlah_marker": len(locked["marker_ids"])}, {"locked": locked}


def _lock_payload(state, args: LockArgs):
    _editable(state)
    option = find_option(state, args.target_id)
    if not option["cost"]:
        raise ToolError("Opsi ini belum dihitung")
    return option_payload(state, option)


TOOLS = {t.name: t for t in (
    Tool("get_pattern_set", "Mengambil pola", "Mengambil potongan pola untuk model dan ukuran pesanan.",
         NoArgs, _pattern_set),
    Tool("plan_lays", "Menyusun rencana hamparan",
         "Menyusun 1-3 opsi hamparan (rasio ukuran x jumlah lapis). Mengganti semua opsi sebelumnya.",
         PlanArgs, _plan),
    Tool("run_nesting", "Mengantrekan nesting marker",
         "Mengantrekan optimasi tata letak untuk opsi dari plan_lays.", NestArgs, _nest),
    Tool("get_nesting_result", "Menunggu hasil nesting",
         "Menunggu sampai semua marker selesai, lalu mengembalikan panjang dan efisiensinya.",
         NoArgs, _nest_result),
    Tool("calc_fabric_cost", "Menghitung kain dan biaya",
         "Menghitung kebutuhan kain, biaya, dan selisih dengan cara manual untuk semua opsi.", NoArgs, _cost),
    Tool("request_approval", "Meminta persetujuan pemilik",
         "Meminta keputusan pemilik dan berhenti sampai dijawab. Wajib sebelum lock_marker.", ApprovalArgs),
    Tool("lock_marker", "Mengunci marker",
         "Mengunci marker untuk dipotong. Server menolak tanpa persetujuan yang sah.",
         LockArgs, _lock, gate="marker", payload=_lock_payload),
)}
