"""Outbox PostgreSQL dan Celery. Semua I/O broker berjalan di luar transaksi."""
from contextlib import contextmanager
from dataclasses import dataclass
import time

from celery import Celery
from kombu.exceptions import OperationalError
from psycopg.errors import CheckViolation
from psycopg.rows import dict_row
from redis.exceptions import RedisError
from shapely.errors import GEOSException

from app.agent.marker import validate_marker

BROKER_ERRORS = (OperationalError, RedisError, OSError)
ERRORS = {"INVALID_REQUEST", "TIMEOUT", "SPARROW_FAILED", "INVALID_PIECE", "BAD_ORIENTATION",
          "OUT_OF_BOUNDS", "QUANTITY_MISMATCH", "COLLISION", "MARKER_TOO_LONG", "INVALID_LENGTH"}


@contextmanager
def celery_broker(url):
    if not url or not url.startswith(("redis://", "rediss://")):
        raise ValueError("REDIS_URL wajib untuk proses nesting.")
    with Celery("mp_coordinator", broker=url, backend=url, set_as_current=False) as app:
        app.conf.update(task_serializer="json", accept_content=["json"], result_accept_content=["json"],
                        result_expires=86400, redis_socket_connect_timeout=3, redis_socket_timeout=5,
                        broker_transport_options={"socket_connect_timeout": 3, "socket_timeout": 5,
                                                  "max_retries": 0})
        yield app


def dispatch(db, broker, run_id, jid):
    """Konfirmasi klaim terpisah dari pengiriman. Pesan dapat terkirim lebih dari sekali."""
    try:
        with db.transaction(run_id) as cur:
            cur.execute("SELECT claim_token,claim_version FROM mp_private.claim_delivery(%s)", (jid,))
            token, version = cur.fetchone()
            cur.execute("SELECT task_id,params FROM public.nesting_jobs WHERE id=%s", (jid,))
            task_id, params = cur.fetchone()
        try:
            broker.send_task("nesting.run", args=[params], kwargs={"tracked": True},
                             task_id=task_id, retry=False, ignore_result=False)
            sent = True
        except BROKER_ERRORS:
            sent = False
        with db.transaction(run_id) as cur:
            cur.execute("SELECT mp_private.finish_delivery(%s,%s,%s::int,%s,%s,30)",
                        (jid, token, version, sent, None if sent else "BROKER_UNAVAILABLE"))
        return sent
    except CheckViolation as exc:
        if exc.diag.message_primary not in {"DELIVERY_NOT_DUE", "DELIVERY_UNAVAILABLE",
                                            "STALE_DELIVERY_CLAIM"}:
            raise
        return False


@dataclass(frozen=True)
class Observation:
    state: str
    retries: int = 0
    progress: int = 0
    marker: dict | None = None
    error: str | None = None


def observe(broker, job):
    meta = broker.backend.get_task_meta(job["task_id"], cache=False)
    if not isinstance(meta, dict) or not isinstance(meta.get("status"), str):
        return Observation("failed", error="INVALID_RESULT")
    status, info = meta["status"], meta.get("result")
    if status in {"PENDING", "QUEUED", "RETRY", "STARTED"} and job["expired"]:
        return Observation("failed", error="RESULT_TIMEOUT")
    if status in {"PENDING", "QUEUED"}:
        return None
    if status == "RETRY":
        # RETRY dapat terlihat berkali-kali. Gunakan hitungan worker pada STARTED/SUCCESS.
        return None
    if status not in {"SUCCESS", "STARTED"}:
        return Observation("failed", error="WORKER_ERROR")
    if not isinstance(info, dict) or info.get("job_id") != job["task_id"]:
        return Observation("failed", error="INVALID_RESULT")
    retries = info.get("retry_count")
    if type(retries) is not int or retries not in range(3):
        return Observation("failed", error="INVALID_RESULT")
    if status == "STARTED":
        try:
            elapsed = time.time() - info["started_at"]
            progress = max(1, min(95, int(100 * elapsed / job["params"]["time_limit_s"])))
        except (KeyError, ValueError, TypeError, OverflowError):
            return Observation("failed", error="INVALID_RESULT")
        return Observation("running", retries, progress)
    if info.get("status") == "failed":
        code = info.get("error")
        return Observation("failed", retries, error=code if isinstance(code, str) and code in ERRORS else "WORKER_ERROR")
    try:
        if info.get("status") != "done":
            raise ValueError
        marker = validate_marker(job["params"], info["marker"])
    except (KeyError, IndexError, ValueError, TypeError, OverflowError, GEOSException):
        return Observation("failed", retries, error="INVALID_MARKER")
    return Observation("done", retries, 100, marker)


def pending_jobs(db, run_id):
    with db.transaction(run_id) as cur:
        cur.row_factory = dict_row
        cur.execute("""
            SELECT j.id,j.task_id,j.params,d.status AS delivery,
                   d.status='sent' AND d.updated_at < now()-interval '24 hours' AS expired,
                   ((d.status IN ('pending','failed') AND d.next_attempt_at<=now())
                     OR (d.status='sending' AND d.lease_until<=now())) AS due
            FROM public.delivery_outbox d JOIN public.nesting_jobs j ON j.id=d.job_id
            JOIN public.lays l ON l.id=j.lay_id JOIN public.plan_options p ON p.id=l.option_id
            JOIN public.agent_runs r ON r.id=p.run_id
            WHERE r.id=%s AND r.status='waiting_nesting' AND p.status='nesting'
              AND j.status IN ('queued','running')
            ORDER BY p.code,l.position
        """, (run_id,))
        return cur.fetchall()
