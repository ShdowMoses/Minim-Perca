"""MP_TEST_POSTGRES=1 pytest tests/test_db_postgres.py. Hanya Docker sekali pakai."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg_pool import PoolClosed, PoolTimeout
import pytest

from app.config import settings
from app.coordinator import coordinator_database
from app.db.pool import ApiDatabase, CoordinatorDatabase
from app.main import app
from app.routers import orders
from app.schemas.order import OrderDraft

pytestmark = pytest.mark.skipif(
    os.getenv("MP_TEST_POSTGRES") != "1", reason="Perlu image lokal postgres:17-alpine"
)
ROOT = Path(__file__).resolve().parents[2] / "supabase"
A, B = uuid4(), uuid4()
CUTTER, INACTIVE, NEW_OWNER = uuid4(), uuid4(), uuid4()


def docker(*args, data=None):
    return subprocess.run(["docker", *args], input=data, capture_output=True,
                            check=True, timeout=45).stdout.decode().strip()


@pytest.fixture(scope="module")
def urls():
    # Tidak menerima DSN dari luar. Semua DDL dikirim lewat docker exec ke ID ini.
    api_pw, jobs_pw = secrets.token_hex(20), secrets.token_hex(20)
    operator_pw = secrets.token_hex(20)
    cid = docker("run", "--rm", "--pull=never", "-d", "-p", "127.0.0.1::5432",
                    "--tmpfs", "/var/lib/postgresql/data:rw,uid=70,gid=70,mode=0700",
                    "-e", "POSTGRES_DB=mp_local_test",
                    "-e", "POSTGRES_PASSWORD=" + secrets.token_hex(20), "postgres:17-alpine")
    try:
        for _ in range(100):
            try:
                docker("exec", cid, "pg_isready", "-h", "127.0.0.1", "-U", "postgres",
                        "-d", "mp_local_test")
                break
            except subprocess.CalledProcessError:
                time.sleep(.2)
        else:
            pytest.fail("PostgreSQL uji tidak siap")
        port = int(docker("port", cid, "5432/tcp").removeprefix("127.0.0.1:"))
        fixture = (ROOT / "local-tests/fixture.sql").read_bytes()
        migration = (ROOT / "migrations/20270102010000_phase_1a_foundation.sql").read_bytes()
        seed = f"""
            RESET ROLE;
            CREATE ROLE mp_api_login LOGIN NOINHERIT PASSWORD '{api_pw}';
            CREATE ROLE mp_jobs_login LOGIN NOINHERIT PASSWORD '{jobs_pw}';
            CREATE ROLE mp_operator_login LOGIN NOINHERIT PASSWORD '{operator_pw}';
            GRANT mp_onboard TO mp_operator_login WITH INHERIT FALSE;
            GRANT mp_api TO mp_api_login WITH INHERIT FALSE;
            GRANT mp_jobs TO mp_jobs_login WITH INHERIT FALSE;
            INSERT INTO auth.users VALUES ('{A}'), ('{B}');
            SELECT mp_private.onboard_owner(id, 'Demo', 'Owner', 2, 3, 20, 10,
                '1','Vendor','cotton',180,45000,'mock') FROM auth.users;
            INSERT INTO auth.users VALUES ('{CUTTER}'), ('{INACTIVE}'), ('{NEW_OWNER}');
            INSERT INTO public.profiles(id,workshop_id,display_name,role,active)
                SELECT '{CUTTER}',workshop_id,'Cutter','cutter',true FROM public.profiles WHERE id='{A}';
            INSERT INTO public.profiles(id,workshop_id,display_name,role,active)
                SELECT '{INACTIVE}',workshop_id,'Disabled','owner',false FROM public.profiles WHERE id='{B}';
        """
        docker("exec", "-i", cid, "psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-U", "postgres",
                "-d", "mp_local_test", data=b"\n".join([fixture, migration, seed.encode()]))
        target = f"127.0.0.1:{port}/mp_local_test?sslmode=disable"
        yield (f"postgresql://mp_api_login:{api_pw}@{target}",
                f"postgresql://mp_jobs_login:{jobs_pw}@{target}",
                f"postgresql://mp_operator_login:{operator_pw}@{target}", cid)
    finally:
        docker("stop", "-t", "3", cid)


@pytest.fixture
def api(urls):
    db = ApiDatabase(urls[0], max_size=1, timeout=1)
    db.open()
    try:
        yield db
    finally:
        db.close()


def test_api_lifespan(urls, monkeypatch):
    monkeypatch.setattr(settings, "database_url", urls[0])
    with TestClient(app) as client:
        db = app.state.db
        assert client.get("/ready").status_code == 200
        assert client.get("/health").status_code == 200
    assert app.state.db is None
    with pytest.raises(PoolClosed):
        db.ready()


def test_reuse_after_commit_and_rollback(api):
    with api.transaction(A) as cur:
        cur.execute("""SELECT pg_backend_pid(), session_user, current_user, mp_private.subject(),
                                current_setting('transaction_isolation'), row_security_active('public.orders')""")
        pid, *info = cur.fetchone()
        assert info == ["mp_api_login", "mp_api", A, "read committed", True]
        cur.execute("SELECT id FROM public.profiles")
        assert cur.fetchall() == [(A,)]
        cur.execute("UPDATE public.workshops SET name='Committed'")
        cur.execute("SET application_name = 'should_be_discarded'")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with api.transaction(A) as cur:
            cur.execute("UPDATE public.workshops SET name='Discarded'")
            cur.execute("SET LOCAL ROLE mp_jobs")
    with api.transaction(B) as cur:
        cur.execute("SHOW application_name")
        assert cur.fetchone()[0] != "should_be_discarded"
        cur.execute("SELECT pg_backend_pid(), id, mp_private.subject() FROM public.profiles")
        assert cur.fetchall() == [(pid, B, B)]
        cur.execute("SELECT name FROM public.workshops")
        assert cur.fetchall() == [("Demo",)]
    with api.transaction(A) as cur:
        cur.execute("SELECT name FROM public.workshops")
        assert cur.fetchone() == ("Committed",)
    assert api.ready()


def test_duplicate_context_and_deferred_commit_error(api):
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="CONTEXT_ALREADY_BOUND"):
        with api.transaction(A) as cur:
            cur.execute("SELECT mp_private.bind_context(%s)", (B,))
    with pytest.raises(psycopg.errors.CheckViolation, match="INVALID_ORDER_TOTAL"):
        with api.transaction(A) as cur:
            cur.execute("""
                INSERT INTO public.orders(workshop_id, created_by, template_ref_id, fabric_type,
                                            fabric_width_cm, needed_by, status)
                SELECT workshop_id, %s, id, 'cotton', 180, current_date + 10, 'ready'
                FROM public.pattern_templates WHERE style='kaos'
            """, (A,))
    assert api.ready()


def test_pool_limit_returns_connection(api):
    with api.transaction(A):
        with pytest.raises(PoolTimeout):
            with api.transaction(B):
                pytest.fail()
    assert api.ready()


def create_run(api, owner: UUID):
    with api.transaction(owner) as cur:
        cur.execute("""
            INSERT INTO public.orders(workshop_id, created_by, template_ref_id, fabric_type,
                                      fabric_width_cm, needed_by, status)
            SELECT workshop_id, %s, id, 'cotton', 180, current_date + 10, 'ready'
            FROM public.pattern_templates WHERE style='kaos' RETURNING id, workshop_id
        """, (owner,))
        order, workshop = cur.fetchone()
        cur.execute("""INSERT INTO public.order_items(workshop_id,order_id,size,qty)
                        VALUES (%s,%s,'M',1)""", (workshop, order))
        cur.execute("""
            INSERT INTO public.agent_runs(workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
            SELECT workshop_id,id,%s,'production','deterministic','test',version
            FROM public.orders WHERE id=%s RETURNING id
        """, (owner, order))
        return cur.fetchone()[0]


def test_jobs_scope_and_parallel_api(api, urls, monkeypatch):
    first, second = create_run(api, A), create_run(api, B)
    same_workshop = create_run(api, A)
    monkeypatch.setenv("DATABASE_JOBS_URL", urls[1])
    with coordinator_database() as jobs:
        assert {first, second, same_workshop} <= set(jobs.pending_runs())
        with jobs.transaction(first) as worker, api.transaction(B) as owner:
            worker.execute("SELECT session_user, current_user, id FROM public.agent_runs")
            assert worker.fetchall() == [("mp_jobs_login", "mp_jobs", first)]
            owner.execute("SELECT id FROM public.agent_runs WHERE id=%s", (first,))
            assert not owner.fetchall()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with jobs.transaction(second) as worker:
                worker.execute("SET LOCAL ROLE mp_api")
        with jobs.transaction(second) as worker:
            worker.execute("SELECT id FROM public.agent_runs")
            assert worker.fetchall() == [(second,)]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with api.transaction(A) as cur:
                cur.execute("SELECT * FROM mp_private.pending_runs()")
    with pytest.raises(PoolClosed):
        jobs.pending_runs()


def test_coordinator_file_explicit_only(urls, tmp_path):
    config = tmp_path / "coordinator.env"
    config.write_text(f"DATABASE_JOBS_URL={urls[1]}\n", encoding="utf-8")
    with coordinator_database(config) as jobs:
        assert isinstance(jobs, CoordinatorDatabase)
        assert isinstance(jobs.pending_runs(), list)


def test_wrong_authenticated_login_is_rejected(api, urls):
    with psycopg.connect(urls[1]) as jobs:
        with pytest.raises(psycopg.OperationalError, match="keanggotaan role"):
            api._verify_login(jobs)


def test_coordinator_entrypoint(urls):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "app.coordinator"],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "DATABASE_JOBS_URL": urls[1]},
        capture_output=True, check=True, timeout=25,
    )
    assert b"Koordinator siap" in result.stdout
    assert urls[1].encode() not in result.stdout + result.stderr


def test_authenticated_profile_isolation(urls, signing, monkeypatch, stub_limits):
    monkeypatch.setattr(settings, "database_url", urls[0])
    with TestClient(app) as client:
        def profile(uid):
            token = signing.sign(uid, override={"user_metadata": {"role": "owner", "user_id": str(B)}})
            return client.get(f"/v1/me?user_id={B}&workshop_id={B}", headers={
                "Authorization": "Bearer " + token, "X-User-ID": str(B), "X-Role": "owner"})

        a, b = profile(A), profile(B)
        assert a.status_code == b.status_code == 200
        assert a.headers["cache-control"] == "no-store"
        assert a.headers["x-request-id"] != b.headers["x-request-id"]
        assert a.json()["workshop_id"] != b.json()["workshop_id"]
        for response, uid in [(a, A), (b, B)]:
            data = response.json()
            assert data["user_id"] == str(uid)
            assert data["workshop"]["id"] == data["workshop_id"]
            assert data["version"] == 1 and data["role"] == "owner"
            assert data["active"] and data["workshop"]["buffer_pct"] == 3
        cutter = profile(CUTTER).json()
        assert cutter["role"] == "cutter" and cutter["workshop"] is None
        for uid in [INACTIVE, uuid4()]:
            result = profile(uid)
            assert result.status_code == 403 and result.json()["error"]["code"] == "PROFILE_REQUIRED"
        with ThreadPoolExecutor(max_workers=6) as workers:
            ids = [A, B, CUTTER] * 5
            responses = list(workers.map(profile, ids))
            assert [r.json()["user_id"] for r in responses] == list(map(str, ids))
        assert client.get("/v1/me").status_code == 401
        assert app.state.db.ready()


def test_operator_cli_and_atomic_rollback(urls, tmp_path, owner_data, signing, monkeypatch, stub_limits):
    config = tmp_path / "operator.env"
    config.write_text(f"DATABASE_OPERATOR_URL={urls[2]}\n", encoding="utf-8")
    path = tmp_path / "owner.json"

    def counts():
        result = docker("exec", urls[3], "psql", "-XAt", "-U", "postgres", "-d", "mp_local_test",
                        "-c", """SELECT (SELECT count(*) FROM public.workshops),
                           (SELECT count(*) FROM public.profiles),
                           (SELECT count(*) FROM public.pattern_templates),
                           (SELECT count(*) FROM public.suppliers)""")
        return tuple(map(int, result.split("|")))

    def run(uid):
        path.write_text(json.dumps({**owner_data, "uid": str(uid)}), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-B", "-m", "scripts.onboard_owner", str(path),
             "--env-file", str(config), "--apply"],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=25)
        assert urls[2].encode() not in result.stdout + result.stderr
        assert not result.stderr
        return result.returncode

    monkeypatch.setattr(settings, "database_url", urls[0])
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer " + signing.sign(NEW_OWNER)}
        assert client.get("/v1/me", headers=headers).status_code == 403
        before = counts()
        assert run(uuid4()) == 1
        assert counts() == before
        assert run(NEW_OWNER) == 0
        after = counts()
        assert tuple(y - x for x, y in zip(before, after)) == (1, 1, 3, 1)
        result = client.get("/v1/me", headers=headers)
        assert result.status_code == 200
        assert result.json()["workshop"]["name"] == owner_data["workshop_name"]
        assert result.json()["display_name"] == owner_data["owner_name"]
        assert run(NEW_OWNER) == 1
        assert counts() == after

    for url in urls[:2]:
        with psycopg.connect(url) as conn:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("SET LOCAL ROLE mp_onboard")


def test_parse_with_real_rls_and_redis(urls, redis_url, signing, monkeypatch):
    monkeypatch.setattr(settings, "database_url", urls[0])
    monkeypatch.setattr(settings, "redis_url", redis_url)
    calls = []

    def parse(text, image):
        calls.append(text)
        return OrderDraft(fabric_type="Cotton")

    monkeypatch.setattr(orders, "parse_order", parse)
    with TestClient(app) as client:
        def post(uid):
            token = signing.sign(uid, override={"user_metadata": {"role": "owner", "user_id": str(A)}})
            return client.post("/orders/parse", data={"text": "kaos"},
                               headers={"Authorization": "Bearer " + token, "X-User-ID": str(A)})

        for uid, code in [(CUTTER, "OWNER_REQUIRED"), (INACTIVE, "PROFILE_REQUIRED"),
                          (uuid4(), "PROFILE_REQUIRED")]:
            result = post(uid)
            assert result.status_code == 403 and result.json()["error"]["code"] == code
        assert not calls
        with ThreadPoolExecutor(max_workers=8) as workers:
            results = list(workers.map(post, [A] * 10))
        assert sorted(r.status_code for r in results) == [200] * 5 + [429] * 5
        assert len(calls) == 5
        assert post(B).status_code == 200
        assert len(calls) == 6
        assert client.get("/v1/me", headers={"Authorization": "Bearer " + signing.sign(A)}).status_code == 200
        assert app.state.db.ready()
