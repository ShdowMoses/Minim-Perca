"""Integrasi outbox hingga API. Hanya fixture Docker lokal, tanpa URL dari host."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.agent.delivery import Observation, celery_broker, dispatch, observe, pending_jobs
from app.agent.pipeline import advance_run, apply_result
from app.agent.production import plan_run
from app.config import settings
from app.coordinator import coordinator_database
from app.main import app
from test_db_postgres import A, B, CUTTER, auth, docker, urls

pytestmark = pytest.mark.skipif(os.getenv("MP_TEST_POSTGRES") != "1", reason="PostgreSQL Docker")


@pytest.fixture
def stack(urls, signing, monkeypatch, stub_limits):
    monkeypatch.setattr(settings, "database_url", urls[0])
    monkeypatch.setenv("DATABASE_JOBS_URL", urls[1])
    with TestClient(app) as client, coordinator_database() as db:
        client.headers.update(auth(signing, A))
        version = client.get("/v1/me").json()["workshop"]["version"]
        assert client.patch("/v1/workshops/current", json={
            "expected_version": version, "time_limit_s": 2}).status_code == 200
        yield client, db


def start(client, *, qty=None, options=1):
    data = dict(template_id="kaos", fabric_type="cotton", fabric_width_cm=180,
                needed_by="2099-01-10", size_qty=qty or {"M": 2}, customer_label="Uji")
    saved = client.post("/v1/orders", headers={"Idempotency-Key": str(uuid4())}, json=data)
    assert saved.status_code == 201, saved.text
    path = saved.headers["location"]
    response = client.post(path + "/runs", headers={"Idempotency-Key": str(uuid4())},
                           json={"expected_version": 1, "max_options": options})
    assert response.status_code == 202, response.text
    return path, UUID(response.json()["run_id"])


@pytest.fixture
def real_worker(redis_server):
    if os.getenv("MP_TEST_SPARROW") != "1":
        pytest.skip("Perlu image minim-perca-worker-test dengan biner Sparrow")
    url, redis_id = redis_server
    password = url.removeprefix("redis://:").partition("@")[0]
    source = Path(__file__).resolve().parents[2] / "worker" / "app"
    # Pakai kode checkout saat ini dan Redis sementara yang sama di namespace jaringan Docker.
    cid = subprocess.run([
        "docker", "run", "--rm", "--pull=never", "-d", "--network", "container:" + redis_id,
        "--mount", f"type=bind,source={source},target=/worker/app,readonly",
        "-w", "/worker/app", "-e", "REDIS_URL", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "minim-perca-worker-test:latest", "celery", "-A", "tasks", "worker", "--pool=solo",
        "--without-mingle", "--without-gossip", "--concurrency=1", "--loglevel=WARNING",
    ], env={**os.environ, "REDIS_URL": f"redis://:{password}@127.0.0.1:6379/4"},
        capture_output=True, text=True, timeout=30, check=True).stdout.strip()
    try:
        with celery_broker(url.rsplit("/", 1)[0] + "/4") as broker:
            yield broker
    finally:
        docker("stop", "-t", "3", cid)


def test_real_sparrow_to_plan(stack, signing, real_worker):
    client, db = stack
    path, rid = start(client)
    poll = f"/v1/runs/{rid}"
    endpoint = poll + "/plan"
    waiting = client.get(endpoint)
    assert waiting.status_code == 202 and waiting.headers["retry-after"] == "2"
    assert client.get(endpoint, headers=auth(signing, B)).status_code == 404
    assert client.get(endpoint, headers=auth(signing, CUTTER)).status_code == 403
    advance_run(db, real_worker, rid)
    jobs = pending_jobs(db, rid)
    assert jobs and all(j["delivery"] == "sent" for j in jobs)
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        advance_run(db, real_worker, rid)
        state = client.get(poll).json()
        if state["status"] in ("failed", "succeeded"):
            break
        time.sleep(.35)
    assert state["status"] == "succeeded", state
    assert state["progress"] == 100 and state["plan_available"]
    assert client.get(path).json()["status"] == "ready_for_review"
    plan = client.get(endpoint)
    assert plan.status_code == 200, plan.text
    result = plan.json()
    assert result["price_per_m"] == 45000 and result["size_qty"]["M"] == 2
    option, = result["options"]
    assert option["approval"] is None and option["cost"]["baseline_m"] is None
    assert option["cost"]["saved_rp"] is None and option["cost"]["cost_rp"] > 0
    assert option["status"] == "ready" and 0 < option["efficiency_pct"] <= 100
    marker = "/v1/markers/" + option["lays"][0]["marker"]["marker_id"]
    placed = client.get(marker)
    assert placed.status_code == 200 and placed.json()["placements"]
    assert client.get(marker, headers=auth(signing, B)).status_code == 404
    assert client.get(marker, headers=auth(signing, CUTTER)).status_code == 403
    for job in jobs:
        assert not apply_result(db, rid, job["id"], observe(real_worker, job))
    assert client.get(endpoint).json() == result
    assert client.patch(path, json={"expected_version": 1, "size_qty": {"S": 1}}).status_code == 200
    assert client.get(endpoint).status_code == 409
    assert client.get(marker).status_code == 404


def test_claim_race_and_expired_takeover(stack):
    client, db = stack
    _, rid = start(client)
    plan_run(db, rid)
    job, = pending_jobs(db, rid)
    with db.transaction(rid) as cur:
        cur.execute("SELECT claim_token,claim_version FROM mp_private.claim_delivery(%s,1)", (job["id"],))
    broker = Mock()
    assert not dispatch(db, broker, rid, job["id"])
    broker.send_task.assert_not_called()
    time.sleep(1.05)
    with ThreadPoolExecutor(2) as pool:
        sent = list(pool.map(lambda _: dispatch(db, broker, rid, job["id"]), range(2)))
    assert sorted(sent) == [False, True]
    broker.send_task.assert_called_once()
    kwargs = broker.send_task.call_args.kwargs
    assert kwargs["task_id"] == str(job["id"]) and kwargs["args"] == [job["params"]]
    assert pending_jobs(db, rid)[0]["delivery"] == "sent"


def test_delivery_failure_and_edit_during_publish(stack):
    client, db = stack
    path, rid = start(client)
    broker = Mock()
    broker.send_task.side_effect = OSError("secret")
    advance_run(db, broker, rid)
    job, = pending_jobs(db, rid)
    assert job["delivery"] == "failed" and not job["due"]
    with db.transaction(rid) as cur:
        cur.execute("SELECT attempts,last_error FROM public.delivery_outbox")
        assert cur.fetchone() == (1, "BROKER_UNAVAILABLE")
    assert not dispatch(db, broker, rid, job["id"])
    broker.send_task.assert_called_once()

    # Koreksi saat send_task harus dapat mengunci pesanan.
    def edit(*args, **kwargs):
        assert client.patch(path, json={"expected_version": 2, "size_qty": {"L": 3}}).status_code == 200

    assert client.patch(path, json={"expected_version": 1, "size_qty": {"S": 1}}).status_code == 200
    retry = client.post(path + "/runs", headers={"Idempotency-Key": str(uuid4())}, json={"expected_version": 2})
    rid = UUID(retry.json()["run_id"])
    plan_run(db, rid)
    job, = pending_jobs(db, rid)
    broker.send_task.side_effect = edit
    assert not dispatch(db, broker, rid, job["id"])
    assert not apply_result(db, rid, job["id"], Observation("failed", error="TIMEOUT"))
    assert client.get(f"/v1/runs/{rid}/plan").status_code == 409


def fake_done(job):
    # Susun mendatar satu set dengan jarak cukup untuk uji biaya independen.
    from shapely.geometry import Polygon

    params = job["params"]
    x, area, parts = 0, 0, []
    for piece in params["pieces"]:
        for _ in range(piece["quantity"]):
            pts = [[a + x, b + 10] for a, b in piece["points"]]
            area += Polygon(pts).area
            parts.append(dict(piece_id=piece["piece_id"], rotation=0, points=pts + [pts[0]]))
            x = max(pt[0] for pt in pts) + 5
    return dict(length_mm=x, fabric_width_mm=1800, efficiency_pct=round(100 * area / (x * 1800), 2),
                placements=parts)


def test_partial_plan_and_duplicate_result(stack, urls, signing):
    client, db = stack
    client.headers.update(auth(signing, B))
    docker("exec", urls[3], "psql", "-U", "postgres", "-d", "mp_local_test", "-c",
           f"UPDATE public.pattern_templates SET consumption_m_per_piece=1.5 WHERE style='kaos' "
           f"AND workshop_id=(SELECT workshop_id FROM public.profiles WHERE id='{B}')")
    path, rid = start(client, qty={"M": 10}, options=2)
    broker = Mock()
    advance_run(db, broker, rid)
    first, second = pending_jobs(db, rid)
    assert apply_result(db, rid, first["id"], Observation("running", 1, 60))
    assert not apply_result(db, rid, first["id"], Observation("running", 1, 40))
    assert not apply_result(db, rid, first["id"], Observation("running", 0, 95))
    broker.backend.get_task_meta.return_value = {"status": "SUCCESS", "result": {
        "status": "done", "marker": fake_done(first), "retry_count": 2, "job_id": first["task_id"]}}
    result = observe(broker, first)
    assert result.state == "done"
    with ThreadPoolExecutor(2) as pool:
        writes = list(pool.map(lambda _: apply_result(db, rid, first["id"], result), range(2)))
    assert sorted(writes) == [False, True]
    endpoint = f"/v1/runs/{rid}/plan"
    partial = client.get(endpoint)
    assert partial.status_code == 200 and partial.json()["option_errors"] == []
    assert client.get(path).json()["status"] == "planning"
    assert apply_result(db, rid, second["id"], Observation("failed", 2, error="TIMEOUT"))
    final = client.get(endpoint).json()
    assert len(final["options"]) == 1 and final["options"][0]["id"] == "A"
    assert final["option_errors"][0]["code"] == "TIMEOUT"
    assert final["option_errors"][0]["id"] == "B"
    cost = final["options"][0]["cost"]
    assert cost["baseline_m"] == "15.00" and cost["saved_rp"] < 0
    assert client.get(path).json()["status"] == "ready_for_review"
    with db.transaction(rid) as cur:
        cur.execute("SELECT count(*) FROM public.markers")
        assert cur.fetchone() == (1,)
        cur.execute("SELECT retry_count FROM public.nesting_jobs")
        assert cur.fetchall() == [(2,), (2,)]


def test_invalid_result_stops_entire_run(stack):
    client, db = stack
    path, rid = start(client)
    broker = Mock()
    advance_run(db, broker, rid)
    job, = pending_jobs(db, rid)
    marker = fake_done(job)
    marker["placements"][0]["rotation"] = 90
    broker.backend.get_task_meta.return_value = {"status": "SUCCESS", "result": {
        "status": "done", "marker": marker, "job_id": job["task_id"], "retry_count": 0}}
    advance_run(db, broker, rid)
    assert client.get(path).json()["status"] == "ready"
    assert client.get(f"/v1/runs/{rid}").json()["status"] == "failed"
    assert client.get(f"/v1/runs/{rid}/plan").json()["error"]["code"] == "RUN_FAILED"
    with db.transaction(rid) as cur:
        cur.execute("SELECT error_code FROM public.nesting_jobs")
        assert cur.fetchone() == ("INVALID_MARKER",)
        cur.execute("SELECT count(*) FROM public.markers")
        assert cur.fetchone() == (0,)
