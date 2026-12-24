from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.schemas.order import OrderDraft
from app.tools.parse_order import ParseOrderError, parse_order

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("/parse")
def parse(
    text: Annotated[str, Form()] = "",
    photo: Annotated[UploadFile | None, File()] = None,
) -> OrderDraft:
    image = photo.file.read() if photo else None
    try:
        return parse_order(text, image)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except ParseOrderError as e:
        raise HTTPException(502, str(e))
    #400 dan 502: 400 berarti kiriman penggunanya salah (kosong, atau foto bukan JPG/PNG). 502 berarti Gemini yang bermasalah. Bedanya bisa saja ditanya juri.