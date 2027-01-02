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
        supplier = (ROOT / "migrations/20270102020000_phase_1b_supplier_access.sql").read_bytes()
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
                "-d", "mp_local_test", data=b"\n".join([fixture, migration, supplier, seed.encode()]))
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


def auth(signing, uid, key=None):
    headers = {"Authorization": "Bearer " + signing.sign(uid, override={"user_metadata": {"role": "owner"}})}
    if key:
        headers["Idempotency-Key"] = str(key)
    return headers


@pytest.fixture
def profile_client(urls, signing, monkeypatch, stub_limits):
    monkeypatch.setattr(settings, "database_url", urls[0])
    with TestClient(app) as client:
        yield client


SUPPLIERS = "/v1/suppliers"
WORKSHOP = "/v1/workshops/current"
OFFER = dict(name="Pemasok A", fabric_type="Linen", width_cm=150, price_per_m=42000)


@pytest.mark.parametrize("uid", [CUTTER, INACTIVE, uuid4()])
def test_profile_permissions(profile_client, signing, uid):
    headers = auth(signing, uid, uuid4())
    for method, path, body in [
        ("GET", SUPPLIERS, None), ("POST", SUPPLIERS, OFFER),
        ("PATCH", WORKSHOP, {"expected_version": 1, "city": "Bogor"}),
        ("PATCH", f"{SUPPLIERS}/{uuid4()}", {"expected_version": 1, "active": False}),
    ]:
        result = profile_client.request(method, path, headers=headers, json=body)
        assert result.status_code == 403
        assert result.json()["error"]["code"] == ("OWNER_REQUIRED" if uid == CUTTER else "PROFILE_REQUIRED")


def test_workshop_concurrent_version_and_history(api, profile_client, signing):
    headers = auth(signing, A)
    initial = profile_client.get("/v1/me", headers=headers).json()["workshop"]
    run = create_run(api, A)

    def save(city):
        return profile_client.patch(WORKSHOP, headers=headers, json={
            "expected_version": initial["version"], "city": city, "buffer_pct": 7.5,
            "end_allowance_cm": 3, "time_limit_s": 45, "max_layers": 10, "max_marker_len_m": 9.5,
        })

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, ["Bandung", "Bogor"]))
    ok, stale = sorted(results, key=lambda r: r.status_code)
    assert ok.status_code == 200 and stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert ok.json()["version"] == initial["version"] + 1
    assert ok.json() == profile_client.get("/v1/me", headers=headers).json()["workshop"]
    assert profile_client.get("/v1/me", headers=auth(signing, B)).json()["workshop"]["city"] is None
    cleared = profile_client.patch(WORKSHOP, headers=headers,
                                    json={"expected_version": ok.json()["version"], "city": None})
    assert cleared.status_code == 200 and cleared.json()["city"] is None
    with api.transaction(A) as cur:
        cur.execute("SELECT input_snapshot FROM public.agent_runs WHERE id=%s", (run,))
        assert cur.fetchone()[0]["buffer_pct"] == initial["buffer_pct"]


def test_supplier_idempotency_update_and_isolation(profile_client, signing):
    client = profile_client
    key = uuid4()
    headers = auth(signing, A, key)
    foreign = auth(signing, B, key)
    data = {**OFFER, "name": " Pemasok Utama ", "is_regular": True}
    created = client.post(SUPPLIERS, json=data, headers=headers)
    assert created.status_code == 201 and created.headers["cache-control"] == "no-store"
    first = created.json()
    assert first["name"] == "Pemasok Utama" and first["version"] == 1
    assert not {"destination_ref", "workshop_id"} & first.keys()
    item = SUPPLIERS + "/" + first["id"]
    patch = {"expected_version": 1, "price_per_m": 50000}
    assert client.patch(item, json=patch, headers=foreign).status_code == 404
    assert first["id"] not in client.get(SUPPLIERS, headers=foreign).text
    other = client.post(SUPPLIERS, json=data, headers=foreign)
    assert other.status_code == 201 and other.json()["id"] != first["id"]
    changed = client.patch(item, json=patch, headers=headers)
    assert changed.status_code == 200 and changed.json()["version"] == 2
    assert changed.json()["price_per_m"] == 50000
    assert client.patch(item, json=patch, headers=headers).status_code == 409
    replay = client.post(SUPPLIERS, headers=headers, json=dict(reversed(list(data.items()))))
    assert replay.status_code == 201 and replay.json() == first
    conflict = client.post(SUPPLIERS, headers=headers, json=OFFER)
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    disabled = client.patch(item, headers=headers, json={"expected_version": 2, "active": False})
    assert disabled.status_code == 200 and disabled.json()["active"] is False
    assert first["id"] not in client.get(SUPPLIERS, headers=headers).text
    all_rows = client.get(SUPPLIERS + "?include_inactive=true", headers=headers)
    assert disabled.json() in all_rows.json()["items"]
    assert "destination_ref" not in all_rows.text


def test_regular_conflicts_and_rollback(profile_client, signing):
    offer = {**OFFER, "fabric_type": "Satin", "is_regular": True}
    first = profile_client.post(SUPPLIERS, headers=auth(signing, A, uuid4()), json=offer)
    assert first.status_code == 201
    headers = auth(signing, A, uuid4())
    duplicate = {**offer, "name": "Vendor B", "fabric_type": "  SATIN "}
    r = profile_client.post(SUPPLIERS, headers=headers, json=duplicate)
    assert r.status_code == 409 and r.json()["error"]["code"] == "REGULAR_CONFLICT"
    # Pembuatan gagal harus membatalkan reservasi kunci dalam transaksi yang sama.
    second = profile_client.post(SUPPLIERS, headers=headers, json={**duplicate, "is_regular": False})
    assert second.status_code == 201
    item = SUPPLIERS + "/" + second.json()["id"]
    promote = {"expected_version": 1, "is_regular": True}
    assert profile_client.patch(item, headers=headers, json=promote).status_code == 409
    assert profile_client.patch(SUPPLIERS + "/" + first.json()["id"], headers=headers,
                                json={"expected_version": 1, "is_regular": False}).status_code == 200
    assert profile_client.patch(item, headers=headers, json=promote).status_code == 200


def test_concurrent_supplier_creation_and_edit(profile_client, signing, api):
    key = uuid4()
    headers = auth(signing, A, key)
    offer = {**OFFER, "fabric_type": "Twill"}
    with api.transaction(A) as cur:
        cur.execute("SELECT mp_private.owner_workshop()")
        workshop = cur.fetchone()[0]
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    (f"suppliers.create:{workshop}:{A}:{key}",))
        waiting = profile_client.post(SUPPLIERS, headers=headers, json=offer)
        assert waiting.status_code == 202 and waiting.headers["retry-after"] == "1"
    with ThreadPoolExecutor(6) as pool:
        posts = list(pool.map(lambda _: profile_client.post(SUPPLIERS, headers=headers, json=offer), range(8)))
    assert {r.status_code for r in posts} <= {201, 202}
    ids = {r.json()["id"] for r in posts if r.status_code == 201}
    assert len(ids) == 1
    rows = profile_client.get(SUPPLIERS, headers=headers).json()["items"]
    assert sum(row["fabric_type"] == "Twill" for row in rows) == 1
    item = SUPPLIERS + "/" + ids.pop()
    with ThreadPoolExecutor(2) as pool:
        updates = list(pool.map(lambda price: profile_client.patch(
            item, headers=headers, json={"expected_version": 1, "price_per_m": price}), [50000, 60000]))
    assert sorted(r.status_code for r in updates) == [200, 409]


def test_supplier_sql_boundaries(api):
    with api.transaction(B) as cur:
        cur.execute("SELECT mp_private.owner_workshop()")
        foreign = cur.fetchone()[0]
    for statement, args in [
        ("SELECT destination_ref FROM public.suppliers", ()),
        ("UPDATE public.suppliers SET destination_ref='other'", ()),
        ("UPDATE public.suppliers SET workshop_id=%s", (foreign,)),
        ("UPDATE public.suppliers SET version=1", ()),
        ("DELETE FROM public.suppliers", ()),
        ("""INSERT INTO public.suppliers(workshop_id,name,fabric_type,width_cm,price_per_m)
            VALUES (%s,'test','other',160,100)""", (foreign,)),
        ("""INSERT INTO public.suppliers(workshop_id,name,fabric_type,width_cm,price_per_m,destination_ref)
            VALUES (mp_private.owner_workshop(),'test','other',160,100,'bad')""", ()),
    ]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with api.transaction(A) as cur:
                cur.execute(statement, args)
    with api.transaction(A) as cur:
        cur.execute("SELECT row_security_active('public.suppliers')")
        assert cur.fetchone() == (True,)
        cur.execute("UPDATE public.suppliers SET active=false WHERE workshop_id=%s", (foreign,))
        assert cur.rowcount == 0


def test_concurrent_regular_price_and_expired_request(profile_client, signing, api, urls):
    keys = [uuid4(), uuid4()]

    def post(i):
        return profile_client.post(SUPPLIERS, headers=auth(signing, A, keys[i]), json={
            **OFFER, "fabric_type": ["Drill", " DRILL "][i], "is_regular": True})

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(post, range(2)))
    assert sorted(r.status_code for r in results) == [201, 409]
    winner = next(i for i, result in enumerate(results) if result.status_code == 201)
    key = keys[winner]
    supplier = results[winner].json()["id"]
    # Simulasikan berlalunya 24 jam di container uji, tanpa mengubah jam host.
    before = docker("exec", urls[3], "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
                    "-U", "postgres", "-d", "mp_local_test", "-c", f"""
        SELECT destination_ref FROM public.suppliers WHERE id='{supplier}';
        UPDATE public.request_keys SET created_at=now()-interval '2 days',
            expires_at=now()-interval '1 day' WHERE key='{key}';
    """)
    assert before == "mock"
    res = profile_client.post(SUPPLIERS, headers=auth(signing, A, key),
                              json={**OFFER, "fabric_type": "Kanvas"})
    assert res.status_code == 201 and res.json()["id"] != supplier
    with api.transaction(A) as cur:
        cur.execute("SELECT count(*) FROM public.request_keys WHERE key=%s", (str(key),))
        assert cur.fetchone() == (1,)


def test_option_supplier_filter_and_historical_price(urls, api, profile_client, signing, monkeypatch):
    run = create_run(api, B)
    monkeypatch.setenv("DATABASE_JOBS_URL", urls[1])
    with coordinator_database() as jobs, jobs.transaction(run) as cur:
        cur.execute("UPDATE public.agent_runs SET status='running' WHERE id=%s", (run,))
        cur.execute("""
            INSERT INTO public.plan_options(id, workshop_id, order_id, run_id, code, title)
            SELECT gen_random_uuid(), workshop_id, order_id, id, 'A', 'Opsi A'
            FROM public.agent_runs WHERE id=%s RETURNING id
        """, (run,))
        option = cur.fetchone()[0]
    path = f"{SUPPLIERS}?option_id={option}"
    headers = auth(signing, B)
    assert profile_client.get(path, headers=auth(signing, A)).status_code == 404
    res = profile_client.get(path, headers=headers)
    assert res.status_code == 200
    row, = res.json()["items"]
    assert row["fabric_type"] == "cotton" and row["width_cm"] == 180
    updated = profile_client.patch(SUPPLIERS + "/" + row["id"], headers=headers,
                                   json={"expected_version": row["version"], "price_per_m": 55000})
    assert updated.status_code == 200
    new_run = create_run(api, B)
    with api.transaction(B) as cur:
        cur.execute("SELECT id, input_snapshot->>'price_per_m' FROM public.agent_runs WHERE id IN (%s,%s)",
                    (run, new_run))
        assert dict(cur.fetchall()) == {run: str(row["price_per_m"]), new_run: "55000"}


def test_workshop_redis_quotas(urls, redis_url, signing, monkeypatch):
    monkeypatch.setattr(settings, "database_url", urls[0])
    monkeypatch.setattr(settings, "redis_url", redis_url)
    monkeypatch.setattr(settings, "rate_profile_writes", 1)
    monkeypatch.setattr(settings, "rate_suppliers", 1)
    with TestClient(app) as client:
        headers = auth(signing, A, uuid4())
        assert client.post(SUPPLIERS, headers=headers, json=OFFER).status_code == 201
        r = client.patch(WORKSHOP, headers=headers, json={"expected_version": 1, "name": "B"})
        assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
        assert client.get(SUPPLIERS, headers=headers).status_code == 200
        assert client.get(SUPPLIERS, headers=headers).status_code == 429
        assert client.get(SUPPLIERS, headers=auth(signing, B)).status_code == 200


# Alur produksi menggunakan PostgreSQL terisolasi, dua login runtime, dan JWT uji.
ORDER_PATH = "/v1/orders"
PRODUCTION_INPUT = dict(template_id="kaos", fabric_type="cotton", fabric_width_cm=180,
                        needed_by="2099-10-02", size_qty={"S": 30, "M": 45, "L": 40, "XL": 10},
                        customer_label="Demo produksi", stated_total=120)


def test_order_correction_and_production(profile_client, signing, api, urls):
    from app.agent.production import plan_run

    client = profile_client
    h = auth(signing, A, uuid4())
    draft = {k: v for k, v in PRODUCTION_INPUT.items() if k != "fabric_width_cm"}
    created = client.post(ORDER_PATH, headers=h, json=draft)
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["status"] == "draft" and first["version"] == 1
    assert first["missing_fields"] == ["fabric_width_cm"] and first["total_mismatch"]
    path = created.headers["location"]
    assert client.get(path, headers=h).json() == first
    assert client.get(path, headers=auth(signing, B)).status_code == 404
    assert client.patch(path, headers=auth(signing, B), json={
        "expected_version": 1, "confirm_total": True}).status_code == 404
    assert client.post(ORDER_PATH, headers=h, json=PRODUCTION_INPUT).status_code == 409
    start = path + "/runs"
    k = auth(signing, A, uuid4())
    res = client.post(start, headers=k, json={"expected_version": 1})
    assert res.json()["error"]["code"] == "MISSING_FIELDS"
    patch = client.patch(path, headers=h, json={"expected_version": 1, "fabric_width_cm": 180})
    assert patch.status_code == 200, patch.text
    assert patch.json()["version"] == 2 and patch.json()["status"] == "draft"
    res = client.post(start, headers=k, json={"expected_version": 2})
    assert res.json()["error"]["code"] == "TOTAL_CONFIRM_REQUIRED"
    confirmed = client.patch(path, headers=h, json={"expected_version": 2, "confirm_total": True})
    assert confirmed.status_code == 200, confirmed.text
    data = confirmed.json()
    assert data["total_confirmed"] and data["total_qty"] == 125 and data["size_qty"]["XXL"] == 0
    assert data["version"] == 3 and data["status"] == "ready"
    assert client.post(ORDER_PATH, headers=h, json=draft).json() == first
    assert client.patch(path, headers=h, json={"expected_version": 2, "goal": "X"}).status_code == 409
    body = {"expected_version": 3, "max_options": 1}
    res = client.post(start, headers=k, json={**body, "supplier_id": str(uuid4())})
    assert res.json()["error"]["code"] == "PRICE_REQUIRED"
    queued = client.post(start, headers=k, json=body)
    assert queued.status_code == 202, queued.text
    rid = UUID(queued.json()["run_id"])
    poll = queued.headers["location"]
    assert client.get(poll, headers=auth(signing, B)).status_code == 404
    assert client.get(poll, headers=h).json() == queued.json()
    assert client.post(start, headers=auth(signing, A, uuid4()), json=body).status_code == 409
    assert client.get(path, headers=h).json()["active_run_id"] == str(rid)
    jobs = CoordinatorDatabase(urls[1])
    jobs.open()
    try:
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _: plan_run(jobs, rid), range(2)))
        assert sorted(outcomes) == ["skipped", "waiting_nesting"]
        with jobs.transaction(rid) as cur:
            cur.execute("SELECT count(*) FROM public.plan_options")
            assert cur.fetchone() == (1,)
            cur.execute("SELECT count(*) FROM public.delivery_outbox WHERE status='pending'")
            count = cur.fetchone()[0]
            assert count > 0
            cur.execute("SELECT params FROM public.nesting_jobs")
            for (params,) in cur.fetchall():
                assert params["pieces"] and params["fabric_width_mm"] == 1800
        state = client.get(poll, headers=h).json()
        assert state["status"] == "waiting_nesting" and len(state["jobs"]) == count
        assert state["last_event_id"] == 3 and not state["plan_available"]
        assert client.post(start, headers=k, json=body).json() == queued.json()
        assert client.post(start, headers=k, json={**body, "max_options": 2}).status_code == 409
        # Tanpa perubahan isi, retry PATCH tidak boleh membatalkan produksi.
        assert client.patch(path, headers=h, json={"expected_version": 3, "size_qty": data["size_qty"]}
                            ).json()["status"] == "planning"
        changed = client.patch(path, headers=h, json={
            "expected_version": 3, "size_qty": {"M": 12, "XL": 15}, "customer_label": "Koreksi"})
        assert changed.status_code == 200, changed.text
        result = changed.json()
        assert result["version"] == 4 and result["total_qty"] == 27 and not result["total_confirmed"]
        assert result["status"] == "draft" and result["size_qty"]["S"] == 0
        stale = client.get(poll, headers=h).json()
        assert stale["status"] == "superseded"
        assert all(j["status"] == "cancelled" for j in stale["jobs"])
        assert plan_run(jobs, rid) == "skipped"
        with jobs.transaction(rid) as cur:
            cur.execute("SELECT count(*) FROM public.delivery_outbox WHERE status='cancelled'")
            assert cur.fetchone() == (count,)
    finally:
        jobs.close()



@pytest.mark.parametrize("uid", [CUTTER, INACTIVE, uuid4()])
def test_production_owner_required(profile_client, signing, uid):
    headers = auth(signing, uid, uuid4())
    path = f"{ORDER_PATH}/{uuid4()}"
    for method, route, payload in [
        ("GET", ORDER_PATH, None), ("POST", ORDER_PATH, PRODUCTION_INPUT),
        ("GET", path, None), ("PATCH", path, {"expected_version": 1, "confirm_total": True}),
        ("POST", path + "/runs", {"expected_version": 1}), ("GET", f"/v1/runs/{uuid4()}", None),
    ]:
        result = profile_client.request(method, route, headers=headers, json=payload)
        assert result.status_code == 403


def test_production_races_and_scoped_keys(profile_client, signing):
    client = profile_client
    h = auth(signing, B, uuid4())
    data = {**PRODUCTION_INPUT, "confirm_total": True}

    def post(_):
        return client.post(ORDER_PATH, headers=h, json=data)

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(post, range(2)))
    assert {r.status_code for r in responses} <= {201, 202}
    original = next(r for r in responses if r.status_code == 201)
    assert all(r.status_code == 202 or r.json() == original.json() for r in responses)
    assert original.json()["total_confirmed"] and original.json()["version"] == 1
    path = original.headers["location"]
    foreign = auth(signing, A, h["Idempotency-Key"])
    other = client.post(ORDER_PATH, headers=foreign, json=data)
    assert other.status_code == 201 and other.headers["location"] != path
    assert client.post(path + "/runs", headers=foreign, json={"expected_version": 1}).status_code == 404
    assert client.get(ORDER_PATH, headers=foreign, params={"cursor": original.json()["order_id"]}).status_code == 422

    def change(n):
        return client.patch(path, headers=h, json={"expected_version": 1, "stated_total": 125,
                                                  "customer_label": f"Uji {n}"})

    with ThreadPoolExecutor(2) as pool:
        assert sorted(r.status_code for r in pool.map(change, range(2))) == [200, 409]
    assert post(0).json() == original.json()
    assert client.get(path, headers=h).json()["version"] == 2

    def run(_):
        return client.post(path + "/runs", headers=auth(signing, B, uuid4()), json={"expected_version": 2})

    with ThreadPoolExecutor(2) as pool:
        assert sorted(r.status_code for r in pool.map(run, range(2))) == [202, 409]
    first = client.get(ORDER_PATH, headers=h, params={"limit": 1}).json()
    assert first["items"][0]["order_id"] == original.json()["order_id"]
    assert first["items"][0]["status"] == "planning"
    assert client.post(ORDER_PATH, headers=auth(signing, B, uuid4()),
                       json={"customer_label": "Kedua"}).status_code == 201
    page = client.get(ORDER_PATH, headers=h, params={"limit": 1}).json()
    assert page["next_cursor"]
    second = client.get(ORDER_PATH, headers=h, params={"limit": 1, "cursor": page["next_cursor"]})
    assert second.json()["items"] == first["items"]


def test_production_failure_and_recovery(profile_client, signing, urls, monkeypatch):
    from app.agent import production

    client = profile_client
    h = auth(signing, B, uuid4())
    saved = client.post(ORDER_PATH, headers=h, json={**PRODUCTION_INPUT, "confirm_total": True})
    path = saved.headers["location"]
    started = client.post(path + "/runs", headers=h, json={"expected_version": 1})
    rid = UUID(started.json()["run_id"])
    poll = started.headers["location"]
    monkeypatch.setenv("DATABASE_JOBS_URL", urls[1])
    with coordinator_database() as db:
        # Kesalahan tak terduga di tengah transaksi tidak meninggalkan opsi parsial.
        def crash(*args):
            raise RuntimeError("simulated interruption")

        with monkeypatch.context() as ctx:
            ctx.setattr(production, "_queue_option", crash)
            with pytest.raises(RuntimeError):
                production.plan_run(db, rid)
        assert client.get(poll, headers=h).json() == started.json()

        real_prepare = production._prepare

        def short_table(snapshot, limit):
            return real_prepare({**snapshot, "max_marker_len_m": 0.1}, limit)

        with monkeypatch.context() as ctx:
            ctx.setattr(production, "_prepare", short_table)
            assert production.plan_run(db, rid) == "failed"
        failed = client.get(poll, headers=h).json()
        assert failed["error"] == "PLAN_INFEASIBLE" and failed["status"] == "failed"
        assert client.get(path, headers=h).json()["status"] == "ready"
        b = {"expected_version": 1, "parent_run_id": str(uuid4()), "reason_code": "retry"}
        retry = auth(signing, B, uuid4())
        assert client.post(path + "/runs", headers=retry, json=b).status_code == 404
        b["parent_run_id"] = str(rid)
        resumed = client.post(path + "/runs", headers=retry, json=b)
        assert resumed.status_code == 202
        def edit_during_geometry(snapshot, limit):
            changed = client.patch(path, headers=h, json={"expected_version": 1, "size_qty": {"M": 125}})
            assert changed.status_code == 200
            return real_prepare(snapshot, limit)

        monkeypatch.setattr(production, "_prepare", edit_during_geometry)
        assert production.plan_run(db, UUID(resumed.json()["run_id"])) == "skipped"
        stale = client.get(resumed.headers["location"], headers=h).json()
        assert stale["status"] == "superseded" and not stale["jobs"]


def test_production_parse_to_saved_order(urls, redis_url, signing, monkeypatch):
    monkeypatch.setattr(settings, "database_url", urls[0])
    # Basis data logis terpisah dari uji yang sengaja menghabiskan kuota parse Owner A.
    monkeypatch.setattr(settings, "redis_url", redis_url.rsplit("/", 1)[0] + "/2")
    monkeypatch.setattr(settings, "rate_order_writes", 2)
    monkeypatch.setattr(orders, "parse_order", lambda *_: OrderDraft(**PRODUCTION_INPUT))
    with TestClient(app) as client:
        h = auth(signing, A, uuid4())
        parsed = client.post("/orders/parse", data={"text": "Pesanan contoh"}, headers=h)
        assert parsed.status_code == 200
        payload = parsed.json()
        payload.pop("missing_fields")
        payload.pop("warnings")
        payload["confirm_total"] = True
        saved = client.post(ORDER_PATH, headers=h, json=payload)
        assert saved.status_code == 201
        assert client.get(saved.headers["location"], headers=h).json() == saved.json()
        assert client.post(ORDER_PATH, headers=h, json=payload).status_code == 201
        assert client.post(ORDER_PATH, headers=h, json=payload).status_code == 429


def test_production_no_fallback_target():
    result = subprocess.run(
        [sys.executable, "-B", "-m", "app.coordinator", "--plan-once"],
        cwd=Path(__file__).resolve().parents[1],
        env={k: v for k, v in os.environ.items() if k != "DATABASE_JOBS_URL"},
        capture_output=True, timeout=15)
    assert result.returncode == 2 and b"DATABASE_JOBS_URL" in result.stderr


def test_production_missing_pattern(profile_client, urls, signing, monkeypatch):
    from app.agent import production

    h = auth(signing, A, uuid4())
    data = {**PRODUCTION_INPUT, "confirm_total": True}
    saved = profile_client.post(ORDER_PATH, headers=h, json=data)
    path = saved.headers["location"]
    started = profile_client.post(path + "/runs", headers=h, json={"expected_version": 1})
    rid = UUID(started.json()["run_id"])

    def missing(*args, **kwargs):
        raise FileNotFoundError("private file path")

    monkeypatch.setattr(production, "get_pattern_set", missing)
    monkeypatch.setenv("DATABASE_JOBS_URL", urls[1])
    with coordinator_database() as db:
        assert production.plan_run(db, rid) == "failed"
    result = profile_client.get(started.headers["location"], headers=h)
    assert result.json()["error"] == "PATTERN_UNAVAILABLE" and "private file path" not in result.text
