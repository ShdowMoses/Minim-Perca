import psycopg
from fastapi import APIRouter, HTTPException, Request

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request) -> dict[str, str]:
    db = getattr(request.app.state, "db", None)
    try:
        if db is not None and db.ready():
            return {"status": "ready"}
    except psycopg.Error:
        pass
    raise HTTPException(status_code=503, detail="Database belum siap")
