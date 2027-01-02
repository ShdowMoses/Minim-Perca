from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, TypeAdapter, ValidationError
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import offcut_owner
from app.schemas.offcut import OffcutDraft
from app.tools.classify_offcut import classify_offcut
from app.tools.parse_order import ParseOrderError
from app.uploads import read_photo_form

router = APIRouter(prefix="/offcuts", tags=["offcuts"])
_WEIGHT = TypeAdapter(Annotated[float, Field(ge=0.1, le=1000)])


@router.post("/classify", dependencies=[Depends(offcut_owner)], openapi_extra={
    "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["photo"], "properties": {
            "photo": {"type": "string", "format": "binary"},
            "weight_kg": {"type": "number", "minimum": 0.1, "maximum": 1000},
        },
    }}}}
})
async def classify(request: Request) -> OffcutDraft:
    """Usulan bahan, warna, dan kelas ukuran dari foto perca pemilik."""
    raw, image = await read_photo_form(request, "weight_kg")
    if image is None:
        raise HTTPException(422, "Foto wajib diisi")
    try:
        weight = _WEIGHT.validate_python(raw) if raw else None
    except ValidationError:
        raise HTTPException(422, "Berat harus antara 0,1 dan 1000 kg") from None
    try:
        return await run_in_threadpool(classify_offcut, image, weight)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except ParseOrderError as exc:
        raise HTTPException(502, str(exc)) from None
