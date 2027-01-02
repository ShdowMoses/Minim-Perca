"""Jalankan dari api dengan python -m scripts.onboard_owner. Khusus operator."""
import argparse
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import psycopg
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.db.pool import _connection_options, verify_login


class OwnerInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_min_length=1,
                              str_max_length=200, allow_inf_nan=False)

    uid: UUID
    workshop_name: str
    owner_name: str
    allowance_cm: Decimal = Field(ge=0)
    buffer: Decimal = Field(ge=0)
    layers: int = Field(strict=True, gt=0, le=2147483647)
    table_m: Decimal = Field(gt=0)
    pattern_revision: str
    vendor: str
    material: str
    width_cm: Decimal = Field(ge=50, le=320)
    price: int = Field(strict=True, gt=0, le=9223372036854775807)
    destination: str

    @field_validator("uid")
    @classmethod
    def require_uid(cls, uid: UUID) -> UUID:
        if not uid.int:
            raise ValueError("UID tidak valid")
        return uid


def onboard_owner(owner: OwnerInput, env_file: Path) -> UUID:
    url = dotenv_values(env_file, interpolate=False).get("DATABASE_OPERATOR_URL")
    if not url:
        raise ValueError("DATABASE_OPERATOR_URL wajib")
    options = _connection_options(url, "mp_operator_login")
    with psycopg.connect(**options) as conn, conn.transaction():
        verify_login(conn, "mp_operator_login", "mp_onboard")
        conn.execute("""
            SET LOCAL ROLE mp_onboard;
            SET LOCAL lock_timeout = '3s';
            SET LOCAL statement_timeout = '15s'
        """)
        workshop, = conn.execute("""
            SELECT mp_private.onboard_owner(
                %(uid)s, %(workshop_name)s, %(owner_name)s, %(allowance_cm)s,
                %(buffer)s, %(layers)s::integer, %(table_m)s, %(pattern_revision)s,
                %(vendor)s, %(material)s, %(width_cm)s, %(price)s::bigint, %(destination)s
            )
        """, owner.model_dump()).fetchone()
    return workshop


def main() -> int:
    parser = argparse.ArgumentParser(description="Validasi satu JSON onboarding owner.", allow_abbrev=False)
    parser.add_argument("input", type=Path)
    parser.add_argument("--env-file", type=Path, help="Berkas operator khusus target.")
    parser.add_argument("--apply", action="store_true", help="Tulis satu workshop ke target.")
    args = parser.parse_args()
    try:
        owner = OwnerInput.model_validate_json(args.input.read_bytes())
    except ValidationError as exc:
        fields = sorted({str(e["loc"][0]) if e["loc"] and e["loc"][0] in OwnerInput.model_fields
                         else "JSON" for e in exc.errors(include_input=False)})
        print("Input tidak valid pada " + ", ".join(fields))
        return 2
    except OSError:
        print("Berkas input tidak dapat dibaca.")
        return 2
    if not args.apply:
        print("Input valid. Database tidak dihubungi.")
        return 0
    if not args.env_file:
        parser.error("--apply memerlukan --env-file")
    try:
        workshop = onboard_owner(owner, args.env_file)
    except psycopg.errors.UniqueViolation:
        print("Data duplikat. Periksa profil UID sebelum mencoba lagi.")
        return 1
    except psycopg.errors.ForeignKeyViolation:
        print("Referensi tidak ditemukan. Periksa UID Supabase Auth.")
        return 1
    except (OSError, ValueError, psycopg.Error):
        print("Onboarding gagal. Periksa konfigurasi operator dan status profil sebelum mengulangi.")
        return 1
    print(f"Onboarding berhasil. Workshop ID = {workshop}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
