from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.agent import runner
from app.auth.dependencies import ApiError, Owner, agent_owner
from app.db.approvals import AlreadyDecided, NotFound, require_run
from app.schemas.agent_run import DecisionIn, RunCreate

router = APIRouter(prefix="/agent", tags=["agent"])
ActiveOwner = Annotated[Owner, Depends(agent_owner)]


@router.post("/runs", status_code=202)
def create_run(body: RunCreate, owner: ActiveOwner) -> dict:
    """Mulai agen untuk pesanan yang sudah dikoreksi pemilik. Pantau lewat GET /agent/runs/{run_id}."""
    if body.order.stated_total is not None and body.order.stated_total != body.order.size_qty.total():
        raise ApiError(409, "TOTAL_CONFIRM_REQUIRED", "Periksa total dan rincian ukuran sebelum melanjutkan.")
    order = body.order.model_dump(mode="json", exclude={"missing_fields", "warnings", "stated_total"})
    try:
        return {"run_id": runner.start(order, body.params.model_dump(), owner)}
    except runner.Busy as e:
        raise HTTPException(429, str(e))
    except runner.PriceRequired:
        raise ApiError(422, "PRICE_REQUIRED", "Isi harga per meter untuk bahan tanpa pemasok.") from None
    except RuntimeError:
        raise HTTPException(503, "Agen belum tersedia") from None


@router.get("/runs/{run_id}")
def get_run(run_id: str, owner: ActiveOwner) -> dict:
    """Status, langkah agen, opsi, dan persetujuan yang sedang ditunggu."""
    try:
        require_run(run_id, owner)
        return runner.get_run(run_id)
    except NotFound as e:
        raise HTTPException(404, str(e))


@router.get("/runs/{run_id}/markers/{marker_id}")
def get_marker(run_id: str, marker_id: str, owner: ActiveOwner) -> dict:
    """Letak semua potongan, untuk digambar atau diekspor."""
    try:
        require_run(run_id, owner)
        return runner.get_marker(run_id, marker_id)
    except NotFound as e:
        raise HTTPException(404, str(e))


@router.post("/runs/{run_id}/retry", status_code=202)
def retry_run(run_id: str, owner: ActiveOwner) -> dict:
    """Lanjutkan run yang gagal dari langkah terakhir, misalnya setelah kuota Gemini pulih."""
    try:
        require_run(run_id, owner)
        runner.retry(run_id)
    except NotFound as e:
        raise HTTPException(404, str(e))
    except runner.Busy as e:
        raise HTTPException(429, str(e))
    return {"run_id": run_id}


@router.post("/approvals/{approval_id}/decision", status_code=202)
def decide(approval_id: str, body: DecisionIn, owner: ActiveOwner) -> dict:
    """Setujui atau tolak satu opsi. Agen langsung lanjut dari titik berhentinya."""
    try:
        return {"run_id": runner.decide(approval_id, body.decision == "approve", body.note, owner)}
    except NotFound as e:
        raise HTTPException(404, str(e))
    except AlreadyDecided as e:
        raise HTTPException(409, str(e))
