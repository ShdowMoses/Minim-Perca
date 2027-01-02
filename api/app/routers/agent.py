from fastapi import APIRouter, HTTPException

from app.agent import runner
from app.db.approvals import AlreadyDecided
from app.schemas.agent_run import DecisionIn, RunCreate

router = APIRouter(prefix="/agent", tags=["agent"])
OWNER = "pemilik-demo"  # ganti dengan pengguna dari token setelah login tersedia


@router.post("/runs", status_code=202)
def create_run(body: RunCreate) -> dict:
    """Mulai agen untuk pesanan yang sudah dikoreksi pemilik. Pantau lewat GET /agent/runs/{run_id}."""
    order = body.order.model_dump(mode="json", exclude={"missing_fields", "warnings", "stated_total"})
    try:
        return {"run_id": runner.start(order, body.params.model_dump())}
    except runner.Busy as e:
        raise HTTPException(429, str(e))
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    """Status, langkah agen, opsi, dan persetujuan yang sedang ditunggu."""
    try:
        return runner.get_run(run_id)
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.get("/runs/{run_id}/markers/{marker_id}")
def get_marker(run_id: str, marker_id: str) -> dict:
    """Letak semua potongan, untuk digambar atau diekspor."""
    try:
        return runner.get_marker(run_id, marker_id)
    except LookupError as e:
        raise HTTPException(404, str(e))


@router.post("/runs/{run_id}/retry", status_code=202)
def retry_run(run_id: str) -> dict:
    """Lanjutkan run yang gagal dari langkah terakhir, misalnya setelah kuota Gemini pulih."""
    try:
        runner.retry(run_id)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except runner.Busy as e:
        raise HTTPException(429, str(e))
    return {"run_id": run_id}


@router.post("/approvals/{approval_id}/decision", status_code=202)
def decide(approval_id: str, body: DecisionIn) -> dict:
    """Setujui atau tolak satu opsi. Agen langsung lanjut dari titik berhentinya."""
    try:
        return {"run_id": runner.decide(approval_id, body.decision == "approve", body.note, OWNER)}
    except LookupError as e:
        raise HTTPException(404, str(e))
    except AlreadyDecided as e:
        raise HTTPException(409, str(e))
