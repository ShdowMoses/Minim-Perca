from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError

from app.auth.jwt import AuthUnavailable


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def private_headers() -> dict[str, str]:
    return {"X-Request-ID": str(uuid4()), "Cache-Control": "no-store"}


async def api_error_response(request: Request, exc: ApiError) -> JSONResponse:
    headers = private_headers()
    if exc.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(
        status_code=exc.status, headers=headers,
        content={"request_id": headers["X-Request-ID"],
                "error": {"code": exc.code, "message": exc.message, "retryable": exc.status == 503}},
    )


def verified_subject(
    request: Request,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> UUID:
    if auth is None or len(request.headers.getlist("authorization")) != 1:
        raise ApiError(401, "UNAUTHORIZED", "Diperlukan satu token Bearer.")
    verifier = getattr(request.app.state, "verifier", None)
    try:
        if verifier is None:
            raise AuthUnavailable
        return verifier.verify(auth.credentials)
    except InvalidTokenError:
        raise ApiError(401, "INVALID_TOKEN", "Token tidak valid atau sudah kedaluwarsa.") from None
    except AuthUnavailable:
        raise ApiError(503, "AUTH_UNAVAILABLE", "Verifikasi sesi belum tersedia.") from None


VerifiedSubject = Annotated[UUID, Depends(verified_subject)]
