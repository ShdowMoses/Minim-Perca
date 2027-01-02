"""Validasi hasil Celery tanpa backend atau kredensial."""
from copy import deepcopy
from unittest.mock import Mock

import pytest

from app.agent.delivery import observe
from app.agent.marker import fingerprint


@pytest.fixture
def task():
    rect = [[0, 0], [20, 0], [20, 10], [0, 10]]
    job = dict(task_id="test", expired=False, params=dict(
        fabric_width_mm=500, max_marker_length_mm=100, spacing_mm=2, edge_margin_mm=10,
        time_limit_s=5, pieces=[dict(piece_id="M", points=rect, quantity=2)]))
    parts = [dict(piece_id="M", rotation=0, points=[[x+offset, y+10] for x, y in rect+[rect[0]]])
             for offset in [0, 25]]
    marker = dict(length_mm=50, fabric_width_mm=500, efficiency_pct=1.6, placements=parts)
    broker = Mock()
    meta = {"status": "SUCCESS", "result": dict(job_id="test", status="done", marker=marker, retry_count=1)}
    broker.backend.get_task_meta.return_value = meta
    return broker, job, meta


def test_validate_closed_shapes_and_fingerprint(task):
    broker, job, meta = task
    result = observe(broker, job)
    assert result.state == "done" and result.retries == 1
    assert fingerprint(dict(reversed(list(result.marker.items())))) == fingerprint(result.marker)
    rotated = meta["result"]["marker"]["placements"][1]
    rotated.update(rotation=180, points=[[45,20],[25,20],[25,10],[45,10],[45,20]])
    assert observe(broker, job).state == "done"


@pytest.mark.parametrize("field,value", [
    ("length_mm", 101), ("length_mm", float("nan")), ("efficiency_pct", 90),
    ("fabric_width_mm", 501), ("placements", []), ("placements", [None]),
])
def test_bad_marker_fields(task, field, value):
    broker, job, meta = task
    meta["result"]["marker"][field] = value
    assert observe(broker, job).error == "INVALID_MARKER"


@pytest.mark.parametrize("change", ["bad-id", "rotation", "shape", "overlap", "margin", "gap", "count"])
def test_placement_rejected(task, change):
    broker, job, meta = task
    parts = meta["result"]["marker"]["placements"]
    if change == "bad-id":
        parts[0]["piece_id"] = "unknown"
    elif change == "rotation":
        parts[0]["rotation"] = 180
    elif change == "shape":
        parts[0]["points"][1][0] = 19
    elif change == "overlap":
        parts[1] = deepcopy(parts[0])
    elif change == "margin":
        parts[0]["points"] = [[x, y-1] for x, y in parts[0]["points"]]
    elif change == "gap":
        parts[1]["points"] = [[x-4, y] for x, y in parts[1]["points"]]
    else:
        parts.pop()
    assert observe(broker, job).error == "INVALID_MARKER"


def test_pending_retry_timeout_and_sanitization(task):
    broker, job, meta = task
    for state in ("PENDING", "RETRY", "QUEUED"):
        meta.update(status=state)
        assert observe(broker, job) is None
        assert observe(broker, {**job, "expired": True}).error == "RESULT_TIMEOUT"
    meta.update(status="STARTED")
    meta["result"]["started_at"] = 0
    assert observe(broker, job).progress == 95
    meta.update(status="SUCCESS")
    meta["result"].update(status="failed", error="raw private data")
    assert observe(broker, job).error == "WORKER_ERROR"
    meta["result"].update(job_id="another-job")
    assert observe(broker, job).error == "INVALID_RESULT"
    meta["result"].update(job_id="test", retry_count=3)
    assert observe(broker, job).error == "INVALID_RESULT"
