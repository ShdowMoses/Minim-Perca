from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.schemas.offcut import OffcutDraft
from app.tools.classify_offcut import classify_offcut
from app.tools.parse_order import MAX_IMAGE_BYTES, ParseOrderError

router = APIRouter(prefix="/offcuts", tags=["offcuts"])


@router.post("/classify")
def classify(
    photo: Annotated[UploadFile, File()],
    weight_kg: Annotated[float | None, Form(ge=0.1, le=1000)] = None,
) -> OffcutDraft:
    """Usulan bahan, warna, dan kelas ukuran dari foto perca (JPG atau PNG). Masih bisa dikoreksi pemilik."""
    try:
        return classify_offcut(photo.file.read(MAX_IMAGE_BYTES + 1), weight_kg)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except ParseOrderError as e:
        raise HTTPException(502, str(e))
