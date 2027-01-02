"""Pool sinkron per proses. Koneksi dan konteks RLS tidak dibagi antarlayanan."""
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import psycopg
from psycopg import Connection, Cursor, sql
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import ConnectionPool


def _connection_options(url: str, login: str) -> dict:
    # Gunakan parser yang sama dengan libpq. Jangan sertakan URI dalam error.
    try:
        params = conninfo_to_dict(url)
    except psycopg.Error:
        raise ValueError("Format URL PostgreSQL tidak valid") from None

    allowed = {"host", "port", "dbname", "user", "password", "sslmode", "sslrootcert"}
    host = params.get("host", "")
    if (not url.startswith(("postgresql://", "postgres://")) or params.keys() - allowed
            or not host or "," in host or not params.get("dbname") or not params.get("password")):
        raise ValueError("Konfigurasi PostgreSQL tidak lengkap atau tidak diizinkan")

    user = params.get("user", "")
    local = host in {"127.0.0.1", "::1", "localhost"}
    # Supavisor memakai login.project_ref, PostgreSQL langsung memakai login.
    if host.endswith(".pooler.supabase.com"):
        if params.get("port", "5432") != "5432":
            raise ValueError("Gunakan Session Pooler port 5432")
        user, _, project = user.partition(".")
        if not project or "." in project:
            raise ValueError("Project reference tidak valid")
    if user != login:
        raise ValueError(f"Koneksi ini memerlukan {login}")
    if not (local and params.get("sslmode") == "disable"):
        if params.get("sslmode") != "verify-full" or not params.get("sslrootcert"):
            raise ValueError("Gunakan sslmode=verify-full dan sslrootcert")

    return dict(params, connect_timeout=5, autocommit=True, prepare_threshold=None)


def verify_login(conn: Connection, login: str, role: str) -> None:
    # Periksa identitas efektif setelah autentikasi, termasuk lewat pooler.
    ok, = conn.execute(
        """
        SELECT current_user = session_user AND session_user = %s
            AND NOT (l.rolsuper OR l.rolbypassrls OR l.rolinherit OR l.rolcreaterole
                    OR l.rolcreatedb OR l.rolreplication)
            AND (SELECT count(*) = 1 AND bool_and(
                    g.rolname = %s AND m.set_option AND NOT m.inherit_option
                    AND NOT m.admin_option AND NOT g.rolsuper AND NOT g.rolbypassrls
                    AND NOT g.rolcreaterole AND NOT g.rolcreatedb AND NOT g.rolreplication)
                FROM pg_catalog.pg_auth_members m
                JOIN pg_catalog.pg_roles g ON g.oid = m.roleid
                WHERE m.member = l.oid)
        FROM pg_catalog.pg_roles l WHERE l.rolname = session_user
        """, (login, role),
    ).fetchone()
    if not ok:
        raise psycopg.OperationalError("Identitas atau keanggotaan role tidak sesuai")


def _reset(conn: Connection) -> None:
    # Koneksi idle dan autocommit. Hapus juga state sesi di luar SET LOCAL.
    conn.execute("DISCARD ALL")


class _Database:
    role: str

    def __init__(self, url: str, *, max_size: int = 4, timeout: float = 5):
        options = _connection_options(url, self.role + "_login")
        self._project = options["user"].partition(".")[2]
        self._pool = ConnectionPool(
            name=self.role,
            kwargs=options,
            open=False, min_size=1, max_size=max_size, timeout=timeout,
            max_waiting=16, configure=self._verify_login,
            check=ConnectionPool.check_connection, reset=_reset,
        )

    def _verify_login(self, conn: Connection) -> None:
        verify_login(conn, self.role + "_login", self.role)

    def open(self) -> None:
        self._pool.open(wait=True, timeout=10)

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def _session(self) -> Iterator[Cursor]:
        with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            # Kirim pengaturan lokal sekaligus agar tidak menambah perjalanan jaringan.
            cur.execute(sql.SQL("""
                SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
                SET LOCAL ROLE {};
                SET LOCAL lock_timeout = '3s';
                SET LOCAL statement_timeout = '15s'
            """).format(sql.Identifier(self.role)))
            yield cur

    @contextmanager
    def transaction(self, subject: UUID) -> Iterator[Cursor]:
        """sub JWT terverifikasi untuk API, ID run internal untuk koordinator."""
        if not isinstance(subject, UUID) or subject.int == 0:
            raise ValueError("Konteks wajib berupa UUID non-nol")
        with self._session() as cur:
            cur.execute("SELECT mp_private.bind_context(%s)", (subject,))
            yield cur


class ApiDatabase(_Database):
    role = "mp_api"

    def check_project(self, origin: str) -> None:
        if self._project and origin != f"https://{self._project}.supabase.co":
            raise ValueError("Proyek Supabase Auth dan Session Pooler berbeda")

    def ready(self) -> bool:
        with self._session() as cur:
            cur.execute("""
                SELECT mp_private.subject() IS NULL
                    AND has_function_privilege('mp_private.bind_context(uuid)', 'EXECUTE')
                    AND row_security_active('public.orders')
            """)
            return cur.fetchone()[0]


class CoordinatorDatabase(_Database):
    role = "mp_jobs"

    def pending_runs(self) -> list[UUID]:
        """Penemuan ID untuk pemulihan, tanpa membaca detail pesanan."""
        with self._session() as cur:
            cur.execute("SELECT run_id FROM mp_private.pending_runs()")
            return [row[0] for row in cur]
