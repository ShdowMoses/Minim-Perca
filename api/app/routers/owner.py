"""Pembatasan JSON, kuota dan transaksi owner untuk endpoint privat."""
from contextlib import contextmanager
from uuid import UUID

import psycopg
from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from psycopg.rows import dict_row

from app.auth.dependencies import ApiError, enforce_limit, private_headers
from app.config import settings


class OwnerRoute(APIRoute):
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
                    raise HTTPException(413, "Data permintaan terlalu besar.")
                return message

            try:
                return await handler(Request(request.scope, bounded_receive))
            except HTTPException as exc:
                if exc.status_code == 413:
                    raise ApiError(413, "PAYLOAD_TOO_LARGE", "Data permintaan terlalu besar.") from None
                raise
            except RequestValidationError:
                # Jangan pantulkan isi body atau nilai header dalam respons validasi.
                raise ApiError(422, "INVALID_INPUT", "Periksa data, versi, dan parameter permintaan.") from None

        return handle


@contextmanager
def owner_transaction(request: Request, response: Response, subject: UUID, *, orders: bool = False):
    response.headers.update(private_headers())
    if orders:
        if request.method == "GET":
            enforce_limit(request, "order-read", str(subject), settings.rate_order_reads)
        else:
            enforce_limit(request, "order-write", str(subject), settings.rate_order_writes)
    elif request.method == "GET":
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
        if exc.diag.constraint_name == "runs_one_active_production":
            raise ApiError(409, "RUN_ACTIVE", "Produksi sedang berjalan.") from None
        if exc.diag.constraint_name == "suppliers_regular":
            raise ApiError(409, "REGULAR_CONFLICT",
                           "Pemasok langganan aktif untuk bahan dan lebar ini sudah ada.") from None
        raise ApiError(409, "DATA_CONFLICT", "Data sudah ada. Muat ulang.") from None
    except psycopg.errors.CheckViolation as exc:
        code = exc.diag.message_primary
        if code in {"ORDER_LOCKED", "ORDER_NOT_EDITABLE", "VERSION_CONFLICT"}:
            raise ApiError(409, code, "Pesanan berubah atau terkunci.") from None
        if code == "PRICE_REQUIRED":
            raise ApiError(422, code, "Pilih pemasok aktif dengan bahan dan lebar yang sesuai.") from None
        if code in {"INVALID_DEADLINE", "INVALID_ORDER_ITEMS", "INVALID_ORDER_TOTAL",
                    "TOTAL_CONFIRM_REQUIRED", "ORDER_NOT_READY"}:
            raise ApiError(422, code, "Periksa rincian dan konfirmasi pesanan.") from None
        raise ApiError(422, "INVALID_INPUT", "Periksa data, versi, dan parameter permintaan.") from None
    except psycopg.DataError:
        raise ApiError(422, "INVALID_INPUT", "Nilai di luar batas yang diizinkan.") from None
    except psycopg.Error:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Database belum tersedia.") from None
