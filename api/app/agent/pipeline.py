"""Satukan perubahan job, marker, opsi dan run secara atomik di bawah lock run."""
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.agent.delivery import BROKER_ERRORS, dispatch, observe, pending_jobs
from app.agent.marker import fingerprint
from app.agent.production import _event, plan_run
from app.schemas.plan import LayResult
from app.tools.calc_fabric_cost import calc_fabric_cost, manual_baseline_m


def _complete_option(cur, row):
    oid = row["option_id"]
    cur.execute("""
        SELECT l.layers,l.ratio,m.length_mm,m.payload_hash
        FROM public.lays l LEFT JOIN public.markers m ON m.lay_id=l.id
        WHERE l.option_id=%s ORDER BY l.position
    """, (oid,))
    layouts = cur.fetchall()
    if not layouts or any(lay["length_mm"] is None for lay in layouts):
        return
    snapshot = row["input_snapshot"]
    manual = snapshot["consumption_m_per_piece"]
    baseline = manual_baseline_m(manual, snapshot["total_qty"]) if manual is not None else None
    cost = calc_fabric_cost(
        [LayResult(marker_length_mm=lay["length_mm"], layers=lay["layers"]) for lay in layouts],
        snapshot["price_per_m"], snapshot["end_allowance_cm"], snapshot["buffer_pct"], baseline,
    )
    # PostgreSQL menghitung ulang biaya, saved_pct dan efisiensi berbobot lapis.
    digest = fingerprint({"order_id": snapshot["order_id"], "version": snapshot["order_version"],
                          "option_id": str(oid), "supplier_id": snapshot["supplier_id"],
                          "price_per_m": snapshot["price_per_m"], "cost": cost.model_dump(mode="json"),
                          "lays": [(l["layers"], l["ratio"], l["payload_hash"]) for l in layouts]})
    cur.execute("""
        UPDATE public.plan_options SET status='ready',cost=%s,payload_hash=%s
        WHERE id=%s AND status='nesting'
    """, (Jsonb(cost.model_dump(mode="json")), digest, oid))
    _event(cur, row, "plan.ready", {"option_id": str(oid)})


def _finish_run(cur, row):
    cur.execute("""
        SELECT bool_or(status IN ('pending','nesting')) AS active,
               bool_or(status='ready') AS ready
        FROM public.plan_options WHERE run_id=%s
    """, (row["id"],))
    summary = cur.fetchone()
    if summary["active"]:
        return
    if summary["ready"]:
        cur.execute("UPDATE public.agent_runs SET status='running' WHERE id=%s", (row["id"],))
        cur.execute("""
            UPDATE public.agent_runs SET status='succeeded',current_step=NULL WHERE id=%s
        """, (row["id"],))
        _event(cur, row, "run.finished", {"status": "succeeded"})
    else:
        cur.execute("""
            UPDATE public.agent_runs SET status='failed',current_step=NULL,error_code='NESTING_FAILED'
            WHERE id=%s
        """, (row["id"],))
        _event(cur, row, "run.failed", {"code": "NESTING_FAILED"})


def apply_result(db, run_id, jid, result):
    """Abaikan hasil terlambat dan duplikat setelah bind_context memperoleh kunci."""
    with db.transaction(run_id) as cur:
        cur.row_factory = dict_row
        cur.execute("""
            SELECT r.id,r.workshop_id,r.input_snapshot,p.id AS option_id,j.lay_id,j.status,
                   j.retry_count,j.progress FROM public.agent_runs r
            JOIN public.plan_options p ON p.run_id=r.id
            JOIN public.lays l ON l.option_id=p.id JOIN public.nesting_jobs j ON j.lay_id=l.id
            WHERE r.id=%s AND j.id=%s AND r.status='waiting_nesting'
              AND p.status='nesting' AND j.status IN ('queued','running')
        """, (run_id, jid))
        row = cur.fetchone()
        if not row:
            return False
        if result.state == "running" and (result.retries < row["retry_count"] or (
                row["status"] == "running" and result.retries == row["retry_count"]
                and result.progress <= row["progress"])):
            return False
        # Beberapa retry dapat selesai di antara dua polling.
        for _ in range(row["retry_count"], result.retries):
            cur.execute("""
                UPDATE public.nesting_jobs SET status='queued',progress=0,retry_count=retry_count+1
                WHERE id=%s
            """, (jid,))
        cur.execute("""
            UPDATE public.nesting_jobs SET status=%s,progress=%s,error_code=%s WHERE id=%s
        """, (result.state, result.progress, result.error, jid))
        if result.state == "running":
            return True
        _event(cur, row, "job.finished", {"job_id": str(jid), "status": result.state,
                                          "error_code": result.error})
        if result.state == "done":
            marker = result.marker
            cur.execute("""
                INSERT INTO public.markers(workshop_id,lay_id,job_id,length_mm,
                                           fabric_width_mm,efficiency_pct,placements,payload_hash)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            """, (row["workshop_id"], row["lay_id"], jid, marker["length_mm"],
                  marker["fabric_width_mm"], marker["efficiency_pct"],
                  Jsonb(marker["placements"]), fingerprint(marker)))
            _complete_option(cur, row)
        else:
            cur.execute("UPDATE public.plan_options SET status='failed' WHERE id=%s", (row["option_id"],))
        _finish_run(cur, row)
        return True


def advance_run(db, broker, run_id):
    """Satu putaran. Tidak menunggu Sparrow atau mengirim saat memegang kunci SQL."""
    plan_run(db, run_id)
    for job in pending_jobs(db, run_id):
        # Klaim kedaluwarsa dapat berarti pesan sudah diterima tetapi konfirmasi putus.
        try:
            result = None if job["delivery"] == "pending" else observe(broker, job)
        except BROKER_ERRORS:
            continue
        if result is not None:
            apply_result(db, run_id, job["id"], result)
        elif job["due"]:
            dispatch(db, broker, run_id, job["id"])
