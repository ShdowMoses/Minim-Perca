"""Task Celery untuk nesting (FR-07). Jalankan dari folder worker/app:
    celery -A tasks worker --loglevel=info --concurrency=1
"""
import os
import time

from celery import Celery
from pydantic import ValidationError

from nesting import NestingError, NestingRequest, run_nesting

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
RETRYABLE = {"TIMEOUT", "SPARROW_FAILED"}  # kekeliruan lain pasti terulang, jadi tidak dicoba lagi

app = Celery("nesting", broker=REDIS_URL, backend=REDIS_URL)
app.conf.update(
    task_acks_late=True,            # job diulang kalau seluruh worker mati sebelum selesai
    worker_prefetch_multiplier=1,   # nesting lama, jangan borong antrean
    result_expires=86400,           # sementara, sampai tabel nesting_jobs ada
)


@app.task(name="nesting.run", bind=True, max_retries=2)  # NFR-08
def nest(self, payload: dict) -> dict:
    try:
        req = NestingRequest(**payload)
    except ValidationError as e:
        return {"status": "failed", "error": "INVALID_REQUEST", "detail": str(e)}

    self.update_state(state="STARTED", meta={
        "started_at": time.time(), "time_limit_s": req.time_limit_s,
    })
    try:
        marker = run_nesting(req, os.getenv("SPARROW_BIN", "sparrow"))
    except NestingError as e:
        if e.code in RETRYABLE and self.request.retries < self.max_retries:
            raise self.retry(countdown=1)
        return {"status": "failed", "error": e.code, "detail": str(e)}
    return {"status": "done", "marker": {**marker, "fabric_width_mm": req.fabric_width_mm}}