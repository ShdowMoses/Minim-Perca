"""Pengaturan dan harga milik workshop dari profil aktif pengguna."""
from contextlib import contextmanager
from hashlib import sha256
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg import sql
from psycopg.rows import dict_row

from app.auth.dependencies import ApiError, VerifiedSubject, enforce_limit, private_headers
from app.config import settings
from app.schemas.profile import Workshop
from app.schemas.workshop import Supplier, SupplierCreate, SupplierList, SupplierPatch, WorkshopPatch


class _ProfileRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            # Batasi JSON termasuk kiriman chunked sebelum FastAPI mengurai body.
            received = 0

            async def bounded_receive():
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > 16 * 1024:
                    raise HTTPException(413, "Data profil terlalu besar.")
                return message

            try:
                return await handler(Request(request.scope, bounded_receive))
            except HTTPException as exc:
                if exc.status_code == 413:
                    raise ApiError(413, "PAYLOAD_TOO_LARGE", "Data profil terlalu besar.") from None
                raise
            except RequestValidationError:
                # Jangan pantulkan isi body atau nilai header dalam respons validasi.
                raise ApiError(422, "INVALID_INPUT", "Periksa data, versi, dan parameter permintaan.") from None

        return handle


router = APIRouter(prefix="/v1", tags=["workshop"], route_class=_ProfileRoute,
                   responses={401: {"description": "Token tidak valid"},
                              403: {"description": "Pemilik aktif diperlukan"},
                              404: {"description": "Data tidak ditemukan"},
                              409: {"description": "Versi, kunci, atau langganan bertentangan"},
                              413: {"description": "JSON melebihi 16 KiB"},
                              422: {"description": "Data tidak valid"},
                              429: {"description": "Kuota habis"},
                              503: {"description": "Layanan belum tersedia"}})

_SUPPLIER = sql.SQL("id, name, fabric_type, width_cm, price_per_m, is_regular, active, version")
_WORKSHOP = sql.SQL("""id, name, city, end_allowance_cm, buffer_pct, max_layers, max_marker_len_m,
                       spacing_mm, edge_margin_mm, time_limit_s, version""")


@contextmanager
def _owner(request: Request, response: Response, subject: UUID):
    response.headers.update(private_headers())
    if request.method == "GET":
        enforce_limit(request, "suppliers", str(subject), settings.rate_suppliers)
    else:
        enforce_limit(request, "profile-write", str(subject), settings.rate_profile_writes)
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Database belum tersedia.")
    try:
        with db.transaction(subject) as cur:
            cur.row_factory = dict_row
            cur.execute("SELECT workshop_id, role FROM public.profiles WHERE id = %s AND active", (subject,))
            profile = cur.fetchone()
            if not profile:
                raise ApiError(403, "PROFILE_REQUIRED", "Profil aktif belum tersedia.")
            if profile["role"] != "owner":
                raise ApiError(403, "OWNER_REQUIRED", "Hanya pemilik konveksi yang diizinkan.")
            yield cur, profile["workshop_id"]
    except psycopg.errors.UniqueViolation as exc:
        if exc.diag.constraint_name == "suppliers_regular":
            raise ApiError(409, "REGULAR_CONFLICT",
                           "Pemasok langganan aktif untuk bahan dan lebar ini sudah ada.") from None
        raise ApiError(409, "DATA_CONFLICT", "Data sudah ada. Muat ulang.") from None
    except (psycopg.errors.CheckViolation, psycopg.DataError):
        raise ApiError(422, "INVALID_INPUT", "Nilai di luar batas yang diizinkan.") from None
    except psycopg.Error:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Database belum tersedia.") from None


def _assignments(changes: dict) -> sql.Composed:
    # Nama kolom hanya dari model PATCH yang menolak field tambahan.
    return sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k in changes)


@router.patch("/workshops/current")
def update_workshop(request: Request, response: Response, subject: VerifiedSubject,
                    body: WorkshopPatch) -> Workshop:
    changes = body.changes()
    with _owner(request, response, subject) as (cur, workshop):
        cur.execute(sql.SQL("""
            UPDATE public.workshops SET {} WHERE id = %s AND version = %s RETURNING {}
        """).format(_assignments(changes), _WORKSHOP),
                    (*changes.values(), workshop, body.expected_version))
        row = cur.fetchone()
        if not row:
            raise ApiError(409, "VERSION_CONFLICT", "Profil sudah berubah. Muat ulang.")
        return Workshop.model_validate(row)


@router.get("/suppliers")
def list_suppliers(request: Request, response: Response, subject: VerifiedSubject,
                   option_id: UUID | None = None, include_inactive: bool = False) -> SupplierList:
    with _owner(request, response, subject) as (cur, workshop):
        condition = sql.SQL("workshop_id = %s")
        params = [workshop]
        if not include_inactive or option_id is not None:
            condition += sql.SQL(" AND active")
        if option_id is not None:
            cur.execute("""
                SELECT inputs->>'fabric_type' AS fabric, (inputs->>'fabric_width_cm')::numeric AS width
                FROM public.plan_options WHERE id = %s AND workshop_id = %s
            """, (option_id, workshop))
            match = cur.fetchone()
            if not match:
                raise ApiError(404, "OPTION_NOT_FOUND", "Opsi tidak ditemukan.")
            condition += sql.SQL(" AND lower(btrim(fabric_type)) = lower(btrim(%s)) AND width_cm = %s")
            params.extend([match["fabric"], match["width"]])
        cur.execute(sql.SQL("""
            SELECT {} FROM public.suppliers WHERE {}
            ORDER BY active DESC, is_regular DESC, price_per_m, id
        """).format(_SUPPLIER, condition), params)
        return SupplierList(items=cur.fetchall())


@router.patch("/suppliers/{supplier_id}")
def update_supplier(request: Request, response: Response, subject: VerifiedSubject,
                    supplier_id: UUID, body: SupplierPatch) -> Supplier:
    changes = body.changes()
    with _owner(request, response, subject) as (cur, workshop):
        cur.execute(sql.SQL("""
            UPDATE public.suppliers SET {}
            WHERE id = %s AND workshop_id = %s AND version = %s RETURNING {}
        """).format(_assignments(changes), _SUPPLIER),
                    (*changes.values(), supplier_id, workshop, body.expected_version))
        row = cur.fetchone()
        if not row:
            cur.execute("SELECT 1 FROM public.suppliers WHERE id = %s AND workshop_id = %s",
                        (supplier_id, workshop))
            if not cur.fetchone():
                raise ApiError(404, "SUPPLIER_NOT_FOUND", "Pemasok tidak ditemukan.")
            raise ApiError(409, "VERSION_CONFLICT", "Data pemasok sudah berubah. Muat ulang.")
        return Supplier.model_validate(row)


@router.post("/suppliers", status_code=201, response_model=Supplier,
             responses={202: {"description": "Pembuatan sedang diproses. Ulangi dengan kunci yang sama."}})
def create_supplier(request: Request, response: Response, subject: VerifiedSubject,
                    body: SupplierCreate, idempotency_key: Annotated[UUID, Header()]):
    if not idempotency_key.int or len(request.headers.getlist("idempotency-key")) != 1:
        raise ApiError(422, "INVALID_INPUT", "Gunakan satu Idempotency-Key UUID non-nol.")
    key = str(idempotency_key)
    digest = sha256(body.model_dump_json().encode()).hexdigest()
    with _owner(request, response, subject) as (cur, workshop):
        # Kunci hanya hidup selama transaksi, termasuk saat rollback.
        cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0)) AS acquired",
                    (f"suppliers.create:{workshop}:{subject}:{key}",))
        if not cur.fetchone()["acquired"]:
            return JSONResponse({"status": "processing", "operation": key}, status_code=202,
                                headers={**private_headers(), "Retry-After": "1"})
        identity = (workshop, subject, key)
        cur.execute("""
            DELETE FROM public.request_keys
            WHERE workshop_id=%s AND actor_id=%s AND operation='suppliers.create'
              AND key=%s AND expires_at <= now()
        """, identity)
        cur.execute("""
            SELECT request_hash, result_ref FROM public.request_keys
            WHERE workshop_id=%s AND actor_id=%s AND operation='suppliers.create' AND key=%s
        """, identity)
        previous = cur.fetchone()
        if previous:
            if previous["request_hash"] != digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "Kunci sudah dipakai untuk data lain.")
            # Data awal deterministik. Jangan kembalikan perubahan PATCH yang lebih baru.
            return Supplier(id=previous["result_ref"], active=True, version=1, **body.model_dump())
        cur.execute("""
            INSERT INTO public.request_keys(workshop_id, actor_id, operation, key, request_hash)
            VALUES (%s, %s, 'suppliers.create', %s, %s)
        """, (*identity, digest))
        cur.execute(sql.SQL("""
            INSERT INTO public.suppliers(workshop_id,name,fabric_type,width_cm,price_per_m,is_regular)
            VALUES (%s,%s,%s,%s,%s,%s) RETURNING {}
        """).format(_SUPPLIER), (workshop, body.name, body.fabric_type, body.width_cm,
                                body.price_per_m, body.is_regular))
        result = Supplier.model_validate(cur.fetchone())
        cur.execute("""
            UPDATE public.request_keys SET result_ref=%s, response_status=201
            WHERE workshop_id=%s AND actor_id=%s AND operation='suppliers.create' AND key=%s
        """, (str(result.id), *identity))
        return result
