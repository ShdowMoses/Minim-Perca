"""Pintu masuk produksi. Snapshot dan pemilihan harga dikerjakan trigger prepare_run."""
from psycopg.types.json import Jsonb

from app.auth.dependencies import ApiError
from app.db.orders import lock_order, read_order
from app.schemas.production import Run, StartRun


def start_run(cur, workshop, subject, order_id, body: StartRun) -> Run:
    locked = lock_order(cur, order_id, body.expected_version)
    order = read_order(cur, order_id)
    if order.active_run_id:
        raise ApiError(409, "RUN_ACTIVE", "Produksi sedang berjalan.")
    if order.missing_fields:
        raise ApiError(422, "MISSING_FIELDS", "Lengkapi " + ", ".join(order.missing_fields) + ".")
    if order.total_mismatch and not order.total_confirmed:
        raise ApiError(422, "TOTAL_CONFIRM_REQUIRED", "Konfirmasi selisih jumlah pada versi pesanan ini.")
    if order.needed_by < locked["today"]:
        raise ApiError(422, "INVALID_DEADLINE", "Perbarui tenggat pesanan.")
    if order.status not in ("ready", "ready_for_review"):
        raise ApiError(422, "ORDER_NOT_READY", "Periksa rincian pesanan.")
    if body.parent_run_id:
        cur.execute("""
            SELECT id FROM public.agent_runs WHERE id=%s AND order_id=%s AND kind='production'
        """, (body.parent_run_id, order_id))
        if not cur.fetchone():
            raise ApiError(404, "RUN_NOT_FOUND", "Run asal tidak ditemukan.")
    cur.execute("""
        INSERT INTO public.agent_runs(workshop_id,order_id,requested_by,kind,orchestrator,
                                      goal,order_version,supplier_id,parent_run_id)
        VALUES (%s,%s,%s,'production','deterministic',%s,%s,%s,%s) RETURNING id
    """, (workshop, order_id, subject, body.goal or order.goal or "Siapkan produksi",
          order.version, body.supplier_id, body.parent_run_id))
    run_id = cur.fetchone()["id"]
    # Preferensi per run masuk event pertama yang append-only, bukan teks instruksi.
    cur.execute("""
        INSERT INTO public.run_events(workshop_id,run_id,event_type,payload)
        VALUES (%s,%s,'production.queued',%s) RETURNING seq
    """, (workshop, run_id, Jsonb({"max_options": body.max_options, "reason_code": body.reason_code})))
    return Run(run_id=run_id, order_id=order_id, order_version=order.version,
               last_event_id=cur.fetchone()["seq"])


def read_run(cur, run_id) -> Run:
    # Satu snapshot baca untuk status, job dan urutan peristiwa.
    cur.execute("""
        SELECT r.id AS run_id,r.order_id,r.order_version,r.status,r.current_step,r.error_code AS error,
               (SELECT coalesce(max(seq),0) FROM public.run_events WHERE run_id=r.id) AS last_event_id,
               EXISTS(SELECT FROM public.plan_options WHERE run_id=r.id AND status='ready') AS plan_available,
               coalesce((SELECT jsonb_agg(jsonb_build_object(
                   'job_id',j.id,'status',j.status,'progress',j.progress) ORDER BY p.code,l.position)
                   FROM public.plan_options p JOIN public.lays l ON l.option_id=p.id
                   JOIN public.nesting_jobs j ON j.lay_id=l.id
                   WHERE p.run_id=r.id AND NOT EXISTS (
                       SELECT FROM public.nesting_jobs newer
                       WHERE newer.lay_id=l.id AND newer.attempt_no>j.attempt_no)), '[]') AS jobs
        FROM public.agent_runs r WHERE r.id=%s AND r.kind='production'
    """, (run_id,))
    row = cur.fetchone()
    if not row:
        raise ApiError(404, "RUN_NOT_FOUND", "Proses produksi tidak ditemukan.")
    jobs = row["jobs"]
    progress = sum(job["progress"] for job in jobs) // max(1, len(jobs))
    return Run(**row, progress=100 if row["status"] == "succeeded" else min(99, progress))
