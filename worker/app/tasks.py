"""Task Celery untuk nesting (FR-07). Jalankan dari folder worker/app:
    celery -A tasks worker --loglevel=info --concurrency=1
"""
import os
import time

from celery import Celery
from celery.exceptions import Ignore, Retry
from pydantic import ValidationError

from nesting import NestingError, NestingRequest, run_nesting

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
RETRYABLE = {"TIMEOUT", "SPARROW_FAILED"}  # kekeliruan lain pasti terulang, jadi tidak dicoba lagi

app = Celery("nesting", broker=REDIS_URL, backend=REDIS_URL)
app.conf.update(
    task_acks_late=True,            # job diulang kalau seluruh worker mati sebelum selesai
    worker_prefetch_multiplier=1,   # nesting lama, jangan borong antrean
    result_expires=86400,           # masa pengambilan hasil oleh koordinator
)


def _execute(task, req):
    task.update_state(state="STARTED", meta={
        "started_at": time.time(), "time_limit_s": req.time_limit_s,
        "job_id": req.job_id, "retry_count": task.request.retries,
    })
    try:
        marker = run_nesting(req, os.getenv("SPARROW_BIN", "sparrow"))
    except NestingError as exc:
        if exc.code in RETRYABLE and task.request.retries < task.max_retries:
            raise task.retry(countdown=1)
        return {"status": "failed", "error": exc.code, "detail": str(exc)}
    return {"status": "done", "marker": {**marker, "fabric_width_mm": req.fabric_width_mm}}


@app.task(name="nesting.run", bind=True, max_retries=2)  # NFR-08
def nest(self, payload: dict, tracked: bool = False) -> dict:
    try:
        req = NestingRequest(**payload)
    except (TypeError, ValidationError):
        if tracked:
            return {"status": "failed", "error": "INVALID_REQUEST",
                    "job_id": self.request.id, "retry_count": self.request.retries}
        return {"status": "failed", "error": "INVALID_REQUEST"}
    if not tracked:
        return _execute(self, req)

    if self.request.id != req.job_id:
        raise Ignore()
    # Duplikat broker memakai UUID sama. Jaga eksekusi sampai hasil tersimpan.
    backend = self.backend
    ttl = req.time_limit_s + 45
    with backend.client.lock(f"mp:nesting:{req.job_id}", timeout=ttl, blocking_timeout=ttl + 5):
        meta = backend.get_task_meta(req.job_id, cache=False)
        if meta["status"] == "SUCCESS":
            raise Ignore()
        retry_key = f"mp:nesting:attempt:{req.job_id}"
        # RETRY dari Celery tidak selalu memuat nomor upaya. Tolak duplikat
        # dari upaya sebelumnya setelah retry terjadwal, termasuk saat countdown.
        if int(backend.client.get(retry_key) or 0) > self.request.retries:
            raise Ignore()
        try:
            result = _execute(self, req)
        except Retry:
            backend.client.set(retry_key, self.request.retries + 1, ex=86400)
            raise
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            result = {"status": "failed", "error": "WORKER_ERROR"}
        result.pop("detail", None)
        result.update(job_id=req.job_id, retry_count=self.request.retries)
        backend.store_result(req.job_id, result, "SUCCESS")
        return result
