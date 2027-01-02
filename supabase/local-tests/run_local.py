"""Uji lokal sekali pakai. Tidak membaca .env, port atau URL database host."""
import io
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "migration.sql": ROOT / "migrations/20270102010000_phase_1a_foundation.sql",
    "supplier.sql": ROOT / "migrations/20270102020000_phase_1b_supplier_access.sql",
    "fixture.sql": ROOT / "local-tests/fixture.sql",
    "checks.sql": ROOT / "local-tests/checks.sql",
    "race.sh": ROOT / "local-tests/race.sh",
}

def main():
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as pack:
        for name, path in FILES.items():
            data = path.read_text(encoding="utf-8-sig").encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            pack.addfile(info, io.BytesIO(data))

    boot = """set -eu
    cd /tmp
    tar xf -
    export PGHOST=/tmp PGUSER=postgres PGDATABASE=mp_local_test LC_ALL=C
    initdb -D "$PGDATA" --no-locale -E UTF8 -A trust --no-sync >/dev/null
    pg_ctl -D "$PGDATA" -l /tmp/pg.log -o "-k /tmp -h 127.0.0.1 -F" -w start >/dev/null
    createdb mp_local_test
    psql -Xq -v ON_ERROR_STOP=1 -f fixture.sql -f migration.sql -f supplier.sql -f checks.sql
    sh -eu race.sh
    echo "PASS: migration, role, RLS, produksi dan konkurensi"
    """
    subprocess.run([
        "docker", "run", "--rm", "--pull=never", "--network=none",
        "--tmpfs", "/var/lib/postgresql/data:rw,uid=70,gid=70,mode=0700",
        "--tmpfs", "/tmp:rw,mode=1777", "-i", "--user", "postgres", "--entrypoint", "sh",
        "postgres:17-alpine", "-ec", boot
    ], input=archive.getvalue(), check=True, timeout=90)

if __name__ == "__main__":
    main()
