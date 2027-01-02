"""Penyimpanan order dalam transaksi mp_api yang telah terikat ke pemilik."""
from datetime import date
from uuid import UUID

from psycopg import sql

from app.auth.dependencies import ApiError
from app.schemas.order import OrderDraft
from app.schemas.production import Order, OrderInput, OrderPage, OrderPatch, OrderSummary


def _label(label, key):
    return label or f"Pesanan #{str(key)[:8].upper()}"


def _view(data: OrderInput, *, order_id, status, version, created_at, updated_at,
          total_confirmed=False, active_run_id=None, locked_option_id=None) -> Order:
    qty = data.size_qty.total()
    mismatch = data.stated_total is not None and data.stated_total != qty
    return Order(**data.model_dump(exclude={"confirm_total"}), order_id=order_id,
                 order_label=_label(data.customer_label, order_id), total_qty=qty,
                 total_mismatch=mismatch, total_confirmed=mismatch and total_confirmed,
                 status=status, version=version, created_at=created_at, updated_at=updated_at,
                 active_run_id=active_run_id, locked_option_id=locked_option_id)


def replay_order(data: OrderInput, ref: dict) -> Order:
    # Simpan hanya referensi dan metadata. Koreksi berikutnya tidak mengubah respons awal.
    return _view(data, **ref, version=1, total_confirmed=data.confirm_total)


def _template(cur, style):
    if style is None:
        return None
    cur.execute("""
        SELECT id FROM public.pattern_templates WHERE style=%s
        ORDER BY created_at DESC,id DESC LIMIT 1
    """, (style.value,))
    row = cur.fetchone()
    if not row:
        raise ApiError(422, "TEMPLATE_NOT_FOUND", "Pola belum tersedia untuk konveksi ini.")
    return row["id"]


def _state(data: OrderInput, today: date):
    qty = data.size_qty.total()
    mismatch = data.stated_total is not None and data.stated_total != qty
    if data.confirm_total and (not qty or not mismatch):
        raise ApiError(422, "INVALID_CONFIRMATION", "Konfirmasi hanya untuk selisih jumlah.")
    if not (data.customer_label or data.template_id or data.fabric_type or data.fabric_width_cm
            or data.needed_by or qty or data.stated_total is not None):
        raise ApiError(422, "EMPTY_ORDER", "Masukkan rincian pesanan.")
    if data.needed_by and data.needed_by < today:
        raise ApiError(422, "INVALID_DEADLINE", "Tenggat sudah lewat menurut waktu Jakarta.")
    draft = OrderDraft.model_validate(data.model_dump())
    return "draft" if draft.missing_fields or (mismatch and not data.confirm_total) else "ready"


def _items(cur, workshop, order_id, data):
    rows = [(workshop, order_id, size, qty)
            for size, qty in data.size_qty.model_dump().items() if qty]
    if rows:
        cur.executemany("""
            INSERT INTO public.order_items(workshop_id,order_id,size,qty) VALUES (%s,%s,%s,%s)
        """, rows)


def _finish(cur, order_id, status, confirmed):
    # Trigger item mereset konfirmasi. Konfirmasikan hanya versi akhir transaksi ini.
    cur.execute("""
        UPDATE public.orders SET status=%s,
            confirmed_total_version=CASE WHEN %s THEN version END
        WHERE id=%s RETURNING id AS order_id,status,created_at,updated_at
    """, (status, confirmed, order_id))
    return cur.fetchone()


def create_order(cur, workshop, subject, data: OrderInput) -> Order:
    cur.execute("SELECT (now() AT TIME ZONE 'Asia/Jakarta')::date AS today")
    status = _state(data, cur.fetchone()["today"])
    template = _template(cur, data.template_id)
    cur.execute("""
        INSERT INTO public.orders(workshop_id,created_by,template_ref_id,customer_label,
                                  fabric_type,fabric_width_cm,needed_by,stated_total,goal)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
    """, (workshop, subject, template, data.customer_label, data.fabric_type,
          data.fabric_width_cm, data.needed_by, data.stated_total, data.goal))
    key = cur.fetchone()["id"]
    _items(cur, workshop, key, data)
    return replay_order(data, _finish(cur, key, status, data.confirm_total))


def read_order(cur, key: UUID) -> Order:
    cur.execute("""
        SELECT o.id AS order_id,o.customer_label,t.style AS template_id,o.fabric_type,
               o.fabric_width_cm,o.needed_by,o.stated_total,o.goal,o.status,o.version,
               o.created_at,o.updated_at,coalesce(o.confirmed_total_version=o.version,false) AS total_confirmed,
               coalesce((SELECT jsonb_object_agg(size,qty) FROM public.order_items
                         WHERE order_id=o.id),'{}') AS size_qty,
               (SELECT id FROM public.agent_runs WHERE order_id=o.id AND kind='production'
                AND status IN ('queued','running','waiting_nesting','waiting_input','waiting_approval')) AS active_run_id,
               (SELECT id FROM public.plan_options WHERE order_id=o.id AND status='locked') AS locked_option_id
        FROM public.orders o LEFT JOIN public.pattern_templates t ON t.id=o.template_ref_id
        WHERE o.id=%s
    """, (key,))
    row = cur.fetchone()
    if not row:
        raise ApiError(404, "ORDER_NOT_FOUND", "Pesanan tidak ditemukan.")
    data = OrderInput(**{field: row.pop(field) for field in OrderInput.model_fields if field in row})
    return _view(data, **row)


def lock_order(cur, key, expected):
    # Kunci induk sebelum membaca ulang item dan run di READ COMMITTED.
    cur.execute("""
        SELECT version,status,template_ref_id,(now() AT TIME ZONE 'Asia/Jakarta')::date AS today
        FROM public.orders WHERE id=%s FOR UPDATE
    """, (key,))
    row = cur.fetchone()
    if not row:
        cur.execute("SELECT id FROM public.orders WHERE id=%s", (key,))
        if not cur.fetchone():
            raise ApiError(404, "ORDER_NOT_FOUND", "Pesanan tidak ditemukan.")
        raise ApiError(409, "ORDER_LOCKED", "Pesanan sudah terkunci.")
    if row["status"] not in ("draft", "ready", "planning", "ready_for_review"):
        raise ApiError(409, "ORDER_LOCKED", "Pesanan sudah terkunci.")
    if row["version"] != expected:
        raise ApiError(409, "VERSION_CONFLICT", "Muat ulang versi terbaru pesanan.")
    return row


def correct_order(cur, workshop, key, patch: OrderPatch) -> Order:
    locked = lock_order(cur, key, patch.expected_version)
    old = read_order(cur, key)
    original = old.model_dump(include=set(OrderInput.model_fields))
    # Jika size_qty dikirim, seluruh peta diganti. Ukuran yang absen menjadi nol.
    fields = patch.model_dump(include=patch.model_fields_set - {"expected_version"})
    data = OrderInput(**{**original, **fields})
    changed = data.model_dump(exclude={"confirm_total"}) != original
    if not changed and ("confirm_total" not in fields or data.confirm_total == old.total_confirmed):
        return old
    status = _state(data, locked["today"])
    template = locked["template_ref_id"] if data.template_id == old.template_id else _template(cur, data.template_id)
    cur.execute("""
        UPDATE public.orders SET status='draft',input_xid=pg_current_xact_id(),
            template_ref_id=%s,customer_label=%s,fabric_type=%s,fabric_width_cm=%s,
            needed_by=%s,stated_total=%s,goal=%s WHERE id=%s
    """, (template, data.customer_label, data.fabric_type, data.fabric_width_cm,
          data.needed_by, data.stated_total, data.goal, key))
    if data.size_qty.model_dump() != old.size_qty.model_dump():
        cur.execute("DELETE FROM public.order_items WHERE order_id=%s", (key,))
        _items(cur, workshop, key, data)
    _finish(cur, key, status, data.confirm_total)
    return read_order(cur, key)


def list_orders(cur, status, cursor, limit) -> OrderPage:
    clauses, args = [], []
    if status:
        clauses.append(sql.SQL("o.status=%s"))
        args.append(status)
    if cursor:
        cur.execute("SELECT created_at FROM public.orders WHERE id=%s", (cursor,))
        anchor = cur.fetchone()
        if not anchor:
            raise ApiError(422, "INVALID_CURSOR", "Kursor tidak tersedia.")
        clauses.append(sql.SQL("(o.created_at,o.id)<(%s,%s)"))
        args.extend([anchor["created_at"], cursor])
    where = sql.SQL("WHERE ") + sql.SQL(" AND ").join(clauses) if clauses else sql.SQL("")
    cur.execute(sql.SQL("""
        SELECT o.id AS order_id,o.customer_label,o.status,o.version,o.needed_by,o.created_at,
               (SELECT coalesce(sum(qty),0) FROM public.order_items WHERE order_id=o.id) AS total_qty
        FROM public.orders o {} ORDER BY o.created_at DESC,o.id DESC LIMIT %s
    """).format(where), (*args, limit+1))
    rows = cur.fetchall()
    items = [OrderSummary(**row, order_label=_label(row["customer_label"], row["order_id"]))
             for row in rows[:limit]]
    return OrderPage(items=items, next_cursor=items[-1].order_id if len(rows) > limit else None)
