from collections.abc import AsyncIterator

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile

from app.tools.parse_order import MAX_IMAGE_BYTES

_MAX_BODY = MAX_IMAGE_BYTES + 64 * 1024  # teks dan pembungkus multipart


class _LimitedRequest(Request):
    async def stream(self) -> AsyncIterator[bytes]:
        # Tetap batasi unggahan tanpa Content-Length, termasuk transfer chunked.
        size = 0
        async for chunk in super().stream():
            size += len(chunk)
            if size > _MAX_BODY:
                raise HTTPException(413, "Ukuran kiriman terlalu besar")
            yield chunk


async def read_photo_form(request: Request, field: str) -> tuple[str, bytes | None]:
    # Form/File deklaratif dibaca FastAPI sebelum dependensi. Tunda sampai izin diperiksa.
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdigit() or len(length) > 19:
            raise HTTPException(400, "Content-Length tidak valid")
        if int(length) > _MAX_BODY:
            raise HTTPException(413, "Ukuran kiriman terlalu besar")

    limited = _LimitedRequest(request.scope, request.receive)
    async with limited.form(max_files=1, max_fields=1, max_part_size=64 * 1024) as form:
        value = form.get(field, "")
        photo = form.get("photo")
        if not isinstance(value, str) or (photo is not None and not isinstance(photo, UploadFile)):
            raise HTTPException(400, "Format kiriman tidak valid")
        image = None
        if photo is not None:
            if photo.size is not None and photo.size > MAX_IMAGE_BYTES:
                raise HTTPException(413, "Ukuran foto maksimal 10 MB")
            image = await photo.read(MAX_IMAGE_BYTES + 1)
            if len(image) > MAX_IMAGE_BYTES:
                raise HTTPException(413, "Ukuran foto maksimal 10 MB")
    return value, image
