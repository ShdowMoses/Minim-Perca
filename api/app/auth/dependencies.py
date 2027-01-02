from typing import Annotated, NamedTuple
from uuid import UUID, uuid4

import psycopg
from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from redis.exceptions import RedisError

from app.auth.jwt import AuthUnavailable
from app.config import settings


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, *, retry_after: int | None = None):
        self.status, self.code, self.message = status, code, message
        self.retry_after = retry_after


def private_headers() -> dict[str, str]:
    return {"X-Request-ID": str(uuid4()), "Cache-Control": "no-store"}


async def api_error_response(request: Request, exc: ApiError) -> JSONResponse:
    headers = private_headers()
    if exc.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if exc.retry_after is not None:
        headers["Retry-After"] = str(exc.retry_after)
    return JSONResponse(
        status_code=exc.status, headers=headers,
        content={"request_id": headers["X-Request-ID"],
                 "error": {"code": exc.code, "message": exc.message, "retryable": exc.status in (429, 503)}},
    )


def enforce_limit(request: Request, scope: str, identity: str, limit: int) -> None:
    limiter = getattr(request.app.state, "limiter", None)
    try:
        if limiter is None:
            raise RedisError()
        wait = limiter.consume(scope, identity, limit)
    except (RedisError, OSError):
        raise ApiError(503, "RATE_LIMIT_UNAVAILABLE", "Kuota belum dapat diperiksa.") from None
    if wait:
        raise ApiError(429, "RATE_LIMITED", "Terlalu banyak permintaan. Coba lagi nanti.",
                       retry_after=wait)


def _auth_failure(request: Request, code: str, message: str) -> ApiError:
    # Gunakan alamat dari ASGI. Proxy tepercaya dikonfigurasi di server.
    host = request.client.host if request.client else "unknown"
    enforce_limit(request, "auth-failure", host, settings.rate_auth_failures)
    return ApiError(401, code, message)


def verified_subject(
    request: Request,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> UUID:
    if auth is None or len(request.headers.getlist("authorization")) != 1:
        raise _auth_failure(request, "UNAUTHORIZED", "Diperlukan satu token Bearer.")
    verifier = getattr(request.app.state, "verifier", None)
    try:
        if verifier is None:
            raise AuthUnavailable
        return verifier.verify(auth.credentials)
    except InvalidTokenError:
        raise _auth_failure(request, "INVALID_TOKEN", "Token tidak valid atau sudah kedaluwarsa.") from None
    except AuthUnavailable:
        raise ApiError(503, "AUTH_UNAVAILABLE", "Verifikasi sesi belum tersedia.") from None


VerifiedSubject = Annotated[UUID, Depends(verified_subject)]


def require_parse_owner(request: Request, subject: VerifiedSubject) -> None:
    enforce_limit(request, "parse", str(subject), settings.rate_parse)
    active_owner(request, subject)


class Owner(NamedTuple):
    subject: UUID
    workshop: UUID


def active_owner(request: Request, subject: UUID) -> Owner:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Database belum tersedia.")
    try:
        with db.transaction(subject) as cur:
            cur.execute("SELECT role, workshop_id FROM public.profiles WHERE id = %s AND active", (subject,))
            profile = cur.fetchone()
    except psycopg.Error:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Profil belum dapat dibaca.") from None
    if not profile:
        raise ApiError(403, "PROFILE_REQUIRED", "Profil aktif belum tersedia.")
    if profile[0] != "owner":
        raise ApiError(403, "OWNER_REQUIRED", "Akses hanya untuk pemilik konveksi.")
    return Owner(subject, profile[1])


def offcut_owner(request: Request, response: Response, subject: VerifiedSubject) -> None:
    response.headers.update(private_headers())
    enforce_limit(request, "offcuts", str(subject), settings.rate_offcuts)
    active_owner(request, subject)


def agent_owner(request: Request, response: Response, subject: VerifiedSubject) -> Owner:
    response.headers.update(private_headers())
    if request.method == "GET":
        enforce_limit(request, "agent-read", str(subject), settings.rate_agent_reads)
    else:
        enforce_limit(request, "agent-write", str(subject), settings.rate_agent)
    owner = active_owner(request, subject)
    if not settings.local_agent_enabled():
        raise ApiError(503, "AGENT_DEMO_DISABLED", "Agen demo lokal tidak aktif.")
    return owner
