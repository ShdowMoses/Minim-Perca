"""Perencanaan deterministik hingga outbox. Tidak mengirim pesan saat memegang lock."""
from uuid import UUID, uuid4

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.db.pool import CoordinatorDatabase
from app.schemas.order import SizeQty
from app.tools.get_pattern_set import get_pattern_set
from app.tools.pattern_adapter import to_nesting_pieces
from app.tools.plan_lays import PlanError, plan_lays


class PatternUnavailable(Exception):
    """Snapshot tidak menunjuk pustaka SVG yang dipasang pada koordinator."""


def _prepare(snapshot: dict, limit: int):
    style, qty = snapshot["template_id"], SizeQty(**snapshot["size_qty"])
    if snapshot["revision"] != "1" or snapshot["source_ref"] != f"api/app/patterns/{style}":
        raise PatternUnavailable("Revisi pola tidak tersedia.")
    seam = snapshot["seam_allowance_cm"]
    width = snapshot["fabric_width_cm"]
    margin = snapshot["edge_margin_mm"]
    options = plan_lays(style, qty, width, snapshot["max_layers"], snapshot["max_marker_len_m"],
                        edge_margin_mm=margin, seam_allowance_cm=seam)[:limit]
    if not options:
        raise PlanError("Tidak ada rencana.")
    pattern = get_pattern_set(style, list(snapshot["size_qty"]), seam)
    prepared = []
    for option in options:
        jobs = []
        for lay in option.lays:
            if not 0 < lay.est_marker_length_m <= snapshot["max_marker_len_m"]:
                raise PlanError("Perkiraan panjang melampaui meja.")
            pieces = to_nesting_pieces(pattern.pieces, lay.ratio)
            if not pieces or any(max(y for _, y in p["points"]) > width * 10 - 2 * margin
                                 for p in pieces):
                raise PlanError("Lebar kain tidak cukup.")
            jobs.append((lay, pieces))
        prepared.append((option, jobs))
    return prepared


def _event(cur, row, kind, payload):
    cur.execute("""
        INSERT INTO public.run_events(workshop_id,run_id,event_type,payload) VALUES (%s,%s,%s,%s)
    """, (row["workshop_id"], row["id"], kind, Jsonb(payload)))


def _queue_option(cur, row, option, jobs):
    ws, oid = row["workshop_id"], uuid4()
    cur.execute("""
        INSERT INTO public.plan_options(id,workshop_id,order_id,run_id,code,title)
        VALUES (%s,%s,%s,%s,%s,%s)
    """, (oid, ws, row["order_id"], row["id"], option.id, option.title))
    lays = [(uuid4(), lay, pieces) for lay, pieces in jobs]
    cur.executemany("""
        INSERT INTO public.lays(id,workshop_id,option_id,position,ratio,layers,est_marker_length_m)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
    """, [(key, ws, oid, i, Jsonb(lay.ratio), lay.layers, lay.est_marker_length_m)
          for i, (key, lay, _) in enumerate(lays, start=1)])
    # Validator SQL memastikan jumlah potong tepat sebelum job/outbox dibuat.
    cur.execute("UPDATE public.plan_options SET status='nesting' WHERE id=%s", (oid,))
    cur.executemany("""
        INSERT INTO public.nesting_jobs(workshop_id,lay_id,params) VALUES (%s,%s,%s)
    """, [(ws, key, Jsonb({"pieces": pieces})) for key, _, pieces in lays])


def plan_run(db: CoordinatorDatabase, run_id: UUID) -> str:
    """Boleh dipanggil ulang atau paralel. Hanya satu transaksi memublikasikan hasil."""
    with db.transaction(run_id) as cur:
        cur.row_factory = dict_row
        cur.execute("""
            SELECT r.id,r.workshop_id,r.order_id,r.input_snapshot,
                   coalesce((e.payload->>'max_options')::int,3) AS max_options
            FROM public.agent_runs r LEFT JOIN public.run_events e
               ON e.run_id=r.id AND e.seq=1 AND e.event_type='production.queued'
            WHERE r.id=%s AND r.kind='production' AND r.status='queued'
        """, (run_id,))
        row = cur.fetchone()
        if not row:
            return "skipped"

    # Geometri SVG dapat memakan waktu. Lepas koneksi selama komputasi.
    try:
        options = _prepare(row["input_snapshot"], row["max_options"])
    except PlanError:
        error = "PLAN_INFEASIBLE"
    except (PatternUnavailable, FileNotFoundError):
        error = "PATTERN_UNAVAILABLE"
    else:
        error = None
    with db.transaction(run_id) as cur:
        # bind_context mengunci order lalu run. Koreksi pemilik bisa menang saat komputasi.
        if error:
            cur.execute("""
                UPDATE public.agent_runs SET status='failed',error_code=%s
                WHERE id=%s AND status='queued'
            """, (error, run_id))
            if not cur.rowcount:
                return "skipped"
            _event(cur, row, "production.failed", {"code": error})
            return "failed"
        cur.execute("""
            UPDATE public.agent_runs SET status='running',current_step='plan_lays'
            WHERE id=%s AND status='queued'
        """, (run_id,))
        if not cur.rowcount:
            return "skipped"
        _event(cur, row, "production.planned", {"options": len(options)})
        for option, jobs in options:
            _queue_option(cur, row, option, jobs)
        cur.execute("""
            UPDATE public.agent_runs SET status='waiting_nesting',current_step='run_nesting'
            WHERE id=%s
        """, (run_id,))
        _event(cur, row, "nesting.queued", {"jobs": sum(len(jobs) for _, jobs in options)})
        return "waiting_nesting"
