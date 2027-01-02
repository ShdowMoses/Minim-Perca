"""Akses DB proses koordinator. Tidak memuat app.config atau api/.env."""
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from dotenv import dotenv_values

from app.db.pool import CoordinatorDatabase


@contextmanager
def coordinator_database(env_file: Path | None = None) -> Iterator[CoordinatorDatabase]:
    """Buka sekali per proses koordinator, setelah fork jika ada."""
    url = os.getenv("DATABASE_JOBS_URL")
    if url is None and env_file is not None:
        url = dotenv_values(env_file, interpolate=False).get("DATABASE_JOBS_URL")
    if not url:
        raise ValueError("DATABASE_JOBS_URL wajib untuk koordinator")

    db = CoordinatorDatabase(url)
    try:
        db.open()
        yield db
    finally:
        db.close()


if __name__ == "__main__":
    # Pemeriksaan koneksi saja, tidak mengambil klaim atau mengirim pekerjaan.
    with coordinator_database(Path.home() / ".minim-perca" / "coordinator.env") as db:
        print(f"Koordinator siap. Jumlah run tertunda = {len(db.pending_runs())}")
