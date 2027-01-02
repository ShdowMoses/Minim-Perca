from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import private_headers, require_parse_owner
from app.schemas.order import OrderDraft
from app.uploads import read_photo_form
from app.tools.parse_order import ParseOrderError, parse_order

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post(
    "/parse", dependencies=[Depends(require_parse_owner)],
    responses={401: {"description": "Token diperlukan atau tidak valid"},
               403: {"description": "Pemilik aktif diperlukan"},
               413: {"description": "Ukuran kiriman terlalu besar"},
               429: {"description": "Kuota parsing habis"},
               503: {"description": "Auth, database atau Redis belum tersedia"}},
    openapi_extra={"requestBody": {"content": {"multipart/form-data": {"schema": {
        "type": "object", "properties": {"text": {"type": "string"},
                                         "photo": {"type": "string", "format": "binary"}},
    }}}}},
)
async def parse(request: Request, response: Response) -> OrderDraft:
    text, image = await read_photo_form(request, "text")
    response.headers.update(private_headers())
    try:
        return await run_in_threadpool(parse_order, text, image)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except ParseOrderError as exc:
        raise HTTPException(502, str(exc)) from None
