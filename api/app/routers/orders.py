from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.auth.dependencies import private_headers, require_parse_owner
from app.schemas.order import OrderDraft
from app.tools.parse_order import MAX_IMAGE_BYTES, ParseOrderError, parse_order

router = APIRouter(prefix="/orders", tags=["orders"])
_MAX_BODY = MAX_IMAGE_BYTES + 64 * 1024  # teks dan pembungkus multipart


class _OrderRequest(Request):
    async def stream(self) -> AsyncIterator[bytes]:
        # Tetap batasi unggahan tanpa Content-Length, termasuk transfer chunked.
        size = 0
        async for chunk in super().stream():
            size += len(chunk)
            if size > _MAX_BODY:
                raise HTTPException(413, "Ukuran kiriman terlalu besar")
            yield chunk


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
    # Form/File deklaratif dibaca FastAPI sebelum dependensi. Tunda sampai izin diperiksa.
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdigit() or len(length) > 19:
            raise HTTPException(400, "Content-Length tidak valid")
        if int(length) > _MAX_BODY:
            raise HTTPException(413, "Ukuran kiriman terlalu besar")

    limited = _OrderRequest(request.scope, request.receive)
    async with limited.form(max_files=1, max_fields=1, max_part_size=64 * 1024) as form:
        text = form.get("text", "")
        photo = form.get("photo")
        if not isinstance(text, str) or (photo is not None and not isinstance(photo, UploadFile)):
            raise HTTPException(400, "Format pesanan tidak valid")
        image = None
        if photo is not None:
            if photo.size is not None and photo.size > MAX_IMAGE_BYTES:
                raise HTTPException(413, "Ukuran foto maksimal 10 MB")
            image = await photo.read(MAX_IMAGE_BYTES + 1)
            if len(image) > MAX_IMAGE_BYTES:
                raise HTTPException(413, "Ukuran foto maksimal 10 MB")

    response.headers.update(private_headers())
    try:
        return await run_in_threadpool(parse_order, text, image)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except ParseOrderError as exc:
        raise HTTPException(502, str(exc)) from None
