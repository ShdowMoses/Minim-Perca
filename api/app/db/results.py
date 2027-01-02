"""Proyeksi dari snapshot produksi dan hasil final, tanpa payload internal broker."""
from app.auth.dependencies import ApiError
from app.db.orders import _label
from app.db.runs import read_run
from app.schemas.results import MarkerDetail, ProductionPlan


def read_plan(cur, run_id):
    run = read_run(cur, run_id)
    if run.status in ("failed", "cancelled", "superseded"):
        raise ApiError(409, "RUN_FAILED", "Rencana tidak tersedia. Periksa status produksi.")
    if not run.plan_available:
        return run

    # Satu snapshot baca. Dilarang mencampur rencana lama dengan koreksi order baru.
    cur.execute("""
        SELECT o.customer_label,t.label,r.input_snapshot,
               p.code AS id,p.id AS option_id,p.title,p.version,p.status,p.efficiency_pct,p.cost,
               CASE WHEN p.status='failed' THEN (
                   SELECT j.error_code FROM public.lays l JOIN public.nesting_jobs j ON j.lay_id=l.id
                   WHERE l.option_id=p.id AND j.status='failed'
                   ORDER BY j.finished_at DESC,j.id DESC LIMIT 1
               ) END AS error_code,
               CASE WHEN p.status='ready' THEN (
                   SELECT jsonb_agg(jsonb_build_object(
                       'lay_id',l.id,'position',l.position,'ratio',l.ratio,'layers',l.layers,
                       'est_marker_length_m',l.est_marker_length_m,
                       'marker',jsonb_build_object('marker_id',m.id,'length_mm',m.length_mm,
                                                   'efficiency_pct',m.efficiency_pct))
                       ORDER BY l.position)
                   FROM public.lays l JOIN public.markers m ON m.lay_id=l.id WHERE l.option_id=p.id
               ) END AS lays
        FROM public.agent_runs r
        JOIN public.orders o ON o.id=r.order_id AND o.version=r.order_version
        JOIN public.pattern_templates t ON t.id=o.template_ref_id
        JOIN public.plan_options p ON p.run_id=r.id
        WHERE r.id=%s AND r.status IN ('running','waiting_nesting','succeeded')
          AND p.status IN ('ready','failed')
        ORDER BY p.code
    """, (run_id,))
    rows = cur.fetchall()
    ready = [r for r in rows if r["status"] == "ready"]
    if not ready:
        raise ApiError(409, "RUN_FAILED", "Rencana sudah digantikan.")
    errors = [{"id": r["id"], "option_id": r["option_id"], "code": r["error_code"] or "NESTING_FAILED"}
              for r in rows if r["status"] == "failed"]
    head = ready[0]
    return ProductionPlan(**head["input_snapshot"], run_id=run_id, template_label=head["label"],
                          order_label=_label(head["customer_label"], run.order_id),
                          options=ready, option_errors=errors)


def read_marker(cur, marker_id):
    cur.execute("""
        SELECT m.id AS marker_id,m.lay_id,m.length_mm,m.fabric_width_mm,
               m.efficiency_pct,m.placements,m.locked_at
        FROM public.markers m JOIN public.lays l ON l.id=m.lay_id
        JOIN public.plan_options p ON p.id=l.option_id
        JOIN public.agent_runs r ON r.id=p.run_id
        JOIN public.orders o ON o.id=r.order_id AND o.version=r.order_version
        WHERE m.id=%s AND p.status='ready' AND r.status IN ('running','waiting_nesting','succeeded')
    """, (marker_id,))
    row = cur.fetchone()
    if not row:
        raise ApiError(404, "MARKER_NOT_FOUND", "Marker tidak tersedia.")
    return MarkerDetail.model_validate(row)
