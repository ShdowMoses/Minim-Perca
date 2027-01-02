"""API pemilik untuk menyimpan koreksi dan memulai produksi secara eksplisit."""
import json
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import JSONResponse

from app.auth.dependencies import ApiError, VerifiedSubject, private_headers
from app.db.orders import correct_order, create_order, list_orders, read_order, replay_order
from app.db.results import read_marker, read_plan
from app.db.runs import read_run, start_run
from app.routers.owner import OwnerRoute, owner_transaction
from app.schemas.results import MarkerDetail, ProductionPlan
from app.schemas.production import Order, OrderInput, OrderPage, OrderPatch, Run, StartRun


router = APIRouter(prefix="/v1", tags=["production"], route_class=OwnerRoute,
                   responses={401: {"description": "Token tidak valid"},
                              403: {"description": "Pemilik aktif diperlukan"},
                              404: {"description": "Data tidak ditemukan"},
                              409: {"description": "Konflik versi, produksi, atau kunci"},
                              429: {"description": "Kuota habis"},
                              503: {"description": "Layanan belum tersedia"}})
Key = Annotated[UUID, Header(alias="Idempotency-Key")]
Status = Literal["draft", "ready", "planning", "ready_for_review", "locked", "purchasing", "purchased", "completed"]


def _post(request, response, subject, key, body, order_id=None):
    if not key.int or len(request.headers.getlist("idempotency-key")) != 1:
        raise ApiError(422, "INVALID_INPUT", "Gunakan satu Idempotency-Key UUID non-nol.")
    is_run = order_id is not None
    operation = "runs.create" if is_run else "orders.create"
    digest = sha256(f"{order_id}:{body.model_dump_json()}".encode()).hexdigest()
    with owner_transaction(request, response, subject, orders=True) as (cur, workshop):
        identity = (workshop, subject, operation, str(key))
        cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS acquired",
                    (f"{operation}:{workshop}:{subject}:{key}",))
        if not cur.fetchone()["acquired"]:
            return JSONResponse({"status": "processing", "operation": str(key)}, status_code=202,
                                headers={**private_headers(), "Retry-After": "1"})
        cur.execute("""
            DELETE FROM public.request_keys WHERE workshop_id=%s AND actor_id=%s
            AND operation=%s AND key=%s AND expires_at<=now()
        """, identity)
        cur.execute("""
            SELECT request_hash,result_ref FROM public.request_keys
            WHERE workshop_id=%s AND actor_id=%s AND operation=%s AND key=%s
        """, identity)
        previous = cur.fetchone()
        if previous:
            if previous["request_hash"] != digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "Kunci sudah dipakai untuk data lain.")
            ref = json.loads(previous["result_ref"])
            result = Run(**ref) if is_run else replay_order(body, ref)
        else:
            if is_run:
                result = start_run(cur, workshop, subject, order_id, body)
                fields = {"run_id", "order_id", "order_version", "last_event_id"}
            else:
                result = create_order(cur, workshop, subject, body)
                fields = {"order_id", "status", "created_at", "updated_at"}
            cur.execute("""
                INSERT INTO public.request_keys(workshop_id,actor_id,operation,key,request_hash)
                VALUES (%s,%s,%s,%s,%s) RETURNING id
            """, (*identity, digest))
            request_id = cur.fetchone()["id"]
            cur.execute("""
                UPDATE public.request_keys SET response_status=%s,result_ref=%s WHERE id=%s
            """, (202 if is_run else 201, result.model_dump_json(include=fields), request_id))
        response.headers["Location"] = (f"/v1/runs/{result.run_id}" if is_run
                                        else f"/v1/orders/{result.order_id}")
        return result


@router.post("/orders", status_code=201, response_model=Order,
             responses={202: {"description": "Ulangi dengan kunci yang sama."}})
def save(request: Request, response: Response, subject: VerifiedSubject, idempotency_key: Key,
         body: OrderInput):
    return _post(request, response, subject, idempotency_key, body)


@router.get("/orders")
def browse(request: Request, response: Response, subject: VerifiedSubject,
           status: Status | None = None, cursor: UUID | None = None,
           limit: Annotated[int, Query(ge=1, le=100)] = 20) -> OrderPage:
    with owner_transaction(request, response, subject, orders=True) as (cur, _):
        return list_orders(cur, status, cursor, limit)


@router.get("/orders/{order_id}")
def detail(request: Request, response: Response, subject: VerifiedSubject, order_id: UUID) -> Order:
    with owner_transaction(request, response, subject, orders=True) as (cur, _):
        return read_order(cur, order_id)


@router.patch("/orders/{order_id}")
def correct(request: Request, response: Response, subject: VerifiedSubject,
            order_id: UUID, body: OrderPatch) -> Order:
    with owner_transaction(request, response, subject, orders=True) as (cur, workshop):
        return correct_order(cur, workshop, order_id, body)


@router.post("/orders/{order_id}/runs", status_code=202, response_model=Run)
def produce(request: Request, response: Response, subject: VerifiedSubject,
            order_id: UUID, idempotency_key: Key, body: StartRun):
    return _post(request, response, subject, idempotency_key, body, order_id)


@router.get("/runs/{run_id}")
def poll(request: Request, response: Response, subject: VerifiedSubject, run_id: UUID) -> Run:
    with owner_transaction(request, response, subject, orders=True) as (cur, _):
        return read_run(cur, run_id)


@router.get("/runs/{run_id}/plan", response_model=ProductionPlan,
            responses={202: {"model": Run, "description": "Rencana masih diproses."}})
def plan(request: Request, response: Response, subject: VerifiedSubject, run_id: UUID):
    with owner_transaction(request, response, subject, orders=True) as (cur, _):
        result = read_plan(cur, run_id)
        if isinstance(result, Run):
            return JSONResponse(result.model_dump(mode="json"), status_code=202,
                                headers={**private_headers(), "Retry-After": "2"})
        return result


@router.get("/markers/{marker_id}")
def marker(request: Request, response: Response, subject: VerifiedSubject, marker_id: UUID) -> MarkerDetail:
    with owner_transaction(request, response, subject, orders=True) as (cur, _):
        return read_marker(cur, marker_id)
