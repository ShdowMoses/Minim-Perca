import psycopg
from fastapi import APIRouter, Request, Response
from psycopg.rows import dict_row

from app.auth.dependencies import ApiError, VerifiedSubject, private_headers
from app.schemas.profile import Profile

router = APIRouter(prefix="/v1", tags=["profile"])


@router.get("/me", responses={401: {"description": "Token diperlukan atau tidak valid"},
                              403: {"description": "Profil aktif diperlukan"},
                              503: {"description": "Auth atau database belum tersedia"}})
def me(request: Request, response: Response, subject: VerifiedSubject) -> Profile:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Database belum tersedia.")
    try:
        with db.transaction(subject) as cur:
            # RLS hanya menampilkan profil aktif sendiri. Cutter tidak melihat detail workshop.
            cur.row_factory = dict_row
            cur.execute("""
                SELECT p.id AS user_id, p.display_name, p.role, p.active, p.version, p.workshop_id,
                       CASE WHEN w.id IS NOT NULL THEN json_build_object(
                           'id', w.id, 'name', w.name, 'city', w.city,
                           'end_allowance_cm', w.end_allowance_cm, 'buffer_pct', w.buffer_pct,
                           'max_layers', w.max_layers, 'max_marker_len_m', w.max_marker_len_m,
                           'spacing_mm', w.spacing_mm, 'edge_margin_mm', w.edge_margin_mm,
                           'time_limit_s', w.time_limit_s, 'version', w.version
                       ) END AS workshop
                FROM public.profiles p
                LEFT JOIN public.workshops w ON w.id = p.workshop_id AND p.role = 'owner'
                WHERE p.id = %s AND p.active
            """, (subject,))
            row = cur.fetchone()
    except psycopg.Error:
        raise ApiError(503, "DATABASE_UNAVAILABLE", "Profil belum dapat dibaca.") from None
    if row is None:
        raise ApiError(403, "PROFILE_REQUIRED", "Profil aktif belum tersedia.")
    response.headers.update(private_headers())
    return Profile.model_validate(row)
