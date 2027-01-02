from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from celery.exceptions import Ignore, Retry

import tasks
from nesting import NestingError, NestingRequest, verify
from test_tasks import PAYLOAD


@pytest.fixture
def tracked(monkeypatch):
    backend = Mock()
    backend.client.lock.return_value = nullcontext()
    backend.get_task_meta.return_value = {"status": "PENDING"}
    backend.client.get.return_value = None
    monkeypatch.setattr(type(tasks.nest._get_current_object()), "backend", backend)
    tasks.nest.push_request(id=PAYLOAD["job_id"], retries=0)
    try:
        yield backend
    finally:
        tasks.nest.pop_request()


def test_duplicate_attempt_ignored(tracked, monkeypatch):
    run = Mock(side_effect=NestingError("TIMEOUT"))
    monkeypatch.setattr(tasks, "run_nesting", run)
    monkeypatch.setattr(tasks.nest, "retry", Mock(side_effect=Retry()))
    with pytest.raises(Retry):
        tasks.nest.run(PAYLOAD, tracked=True)
    tracked.client.set.assert_called_once_with("mp:nesting:attempt:uji-1", 1, ex=86400)
    tracked.client.get.return_value = b"1"
    with pytest.raises(Ignore):
        tasks.nest.run(PAYLOAD, tracked=True)
    assert run.call_count == 1


def test_done_and_wrong_id_ignored(tracked):
    tracked.get_task_meta.return_value = {"status": "SUCCESS"}
    with pytest.raises(Ignore):
        tasks.nest.run(PAYLOAD, tracked=True)
    with pytest.raises(Ignore):
        tasks.nest.run({**PAYLOAD, "job_id": "wrong"}, tracked=True)
    tracked.store_result.assert_not_called()


@pytest.mark.parametrize("idx,angle,shift", [
    (-1, 0, [0, 0]), (1, 0, [0, 0]), (0, .2, [0, 0]), (0, 0, [float("nan"), 0])
])
def test_invalid_transform(idx, angle, shift):
    item = {"item_id": idx, "transformation": {"rotation": angle, "translation": shift}}
    with pytest.raises(NestingError):
        verify(NestingRequest(**PAYLOAD), {"strip_width": 1000, "layout": {"placed_items": [item]}})
