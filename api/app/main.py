from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import ApiError, api_error_response
from app.auth.jwt import TokenVerifier
from app.config import settings
from app.db.pool import ApiDatabase
from app.rate_limit import RateLimiter
from app.routers import health, me, orders, production, workshop


@asynccontextmanager
async def lifespan(app: FastAPI):
    # /health tetap tersedia tanpa DB. Rute privat membutuhkan DB dan Redis.
    db = ApiDatabase(settings.database_url) if settings.database_url else None
    verifier = TokenVerifier(settings.supabase_url) if settings.supabase_url else None
    if db and verifier:
        db.check_project(settings.supabase_url)
    limiter = RateLimiter(settings.redis_url)
    app.state.limiter = limiter
    app.state.verifier = verifier
    app.state.db = db
    try:
        if db is not None:
            await run_in_threadpool(db.open)
        yield
    finally:
        app.state.limiter = None
        await run_in_threadpool(limiter.close)
        app.state.verifier = None
        app.state.db = None
        if db is not None:
            await run_in_threadpool(db.close)


app = FastAPI(title="Minim Perca API", version="0.1.0", lifespan=lifespan)
app.add_exception_handler(ApiError, api_error_response)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)

app.include_router(health.router)
app.include_router(orders.router)
app.include_router(me.router)
app.include_router(workshop.router)
app.include_router(production.router)
