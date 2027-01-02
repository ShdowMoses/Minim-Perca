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


def main():
    import argparse
    import time

    parser = argparse.ArgumentParser(description="Koordinator produksi Minim-Perca.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan-once", action="store_true", help="Proses hingga outbox sekali.")
    mode.add_argument("--once", action="store_true", help="Rencanakan, kirim dan ambil hasil sekali.")
    mode.add_argument("--watch", action="store_true", help="Ulangi sampai dihentikan.")
    args = parser.parse_args()
    if not (args.plan_once or args.once or args.watch):
        with coordinator_database(Path.home() / ".minim-perca" / "coordinator.env") as db:
            print(f"Koordinator siap. Jumlah run tertunda = {len(db.pending_runs())}")
        return
    if not os.getenv("DATABASE_JOBS_URL"):
        parser.error("Mode tulis memerlukan DATABASE_JOBS_URL eksplisit.")
    if not args.plan_once and not os.getenv("REDIS_URL"):
        parser.error("Pengiriman memerlukan REDIS_URL eksplisit.")

    with coordinator_database() as db:
        if args.plan_once:
            from app.agent.production import plan_run

            for run_id in db.pending_runs():
                print(f"{run_id}: {plan_run(db, run_id)}")
            return

        from app.agent.delivery import celery_broker
        from app.agent.pipeline import advance_run

        with celery_broker(os.environ["REDIS_URL"]) as broker:
            while True:
                failed = False
                for run_id in db.pending_runs():
                    try:
                        advance_run(db, broker, run_id)
                    except Exception as exc:
                        # Kegagalan satu run tidak menghentikan antrean lain. Jangan log URI.
                        print(f"Run {run_id} tertunda ({type(exc).__name__})", flush=True)
                        failed = True
                if args.once:
                    if failed:
                        raise SystemExit(1)
                    return
                time.sleep(2)


if __name__ == "__main__":
    main()
