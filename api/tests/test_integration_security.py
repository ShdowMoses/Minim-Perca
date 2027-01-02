"""Tanpa akses ke Supabase, Gemini, pemasok, atau broker eksternal."""
import warnings
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisError

from app import uploads
from app.agent import graph, runner, tools
from app.config import settings
from app.db import approvals
from app.main import app


def test_merged_routes_once():
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Duplicate Operation ID.*")
        app.openapi_schema = None
        schema = app.openapi()
    routes = [(method, path) for path, spec in schema["paths"].items() for method in spec]
    assert len(routes) == 16
    assert ("get", "/v1/me") in routes and ("get", "/v1/suppliers") in routes
    assert ("post", "/orders/parse") in routes and ("post", "/agent/runs") in routes
    assert ("post", "/offcuts/classify") in routes and ("get", "/print/{token}.{ext}") in routes


@pytest.mark.parametrize("method,path", [
    ("GET", "/agent/runs/unknown"),
    ("GET", "/agent/runs/unknown/markers/unknown"),
    ("POST", "/agent/approvals/unknown/decision"),
    ("POST", "/agent/runs/unknown/retry"),
    ("POST", "/agent/runs"),
    ("POST", "/offcuts/classify"),
])
def test_missing_token_before_resources(method, path, stub_limits, monkeypatch):
    monkeypatch.setattr(uploads._LimitedRequest, "form", lambda *_a, **_k: pytest.fail("body read"))
    with TestClient(app) as client:
        r = client.request(method, path, headers={"X-User-ID": str(uuid4()), "X-Role": "owner"})
        assert r.status_code == 401
        assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/offcuts/classify", "/agent/runs", "/agent/runs/demo/retry"])
def test_rate_limit_fails_closed(owner_client, path, stub_limits):
    stub_limits.consume.return_value = 11
    r = owner_client.post(path)
    assert r.status_code == 429 and r.headers["retry-after"] == "11"
    stub_limits.consume.side_effect = RedisError()
    assert owner_client.post(path).status_code == 503
    app.state.db.transaction.assert_not_called()


@pytest.mark.parametrize("demo,db,broker", [
    (False, "", "redis://localhost:6379"),
    (True, "postgresql://invalid.invalid/postgres", "redis://localhost:6379"),
    (True, "", "redis://remote.invalid:6379"),
])
def test_no_legacy_dispatch_or_schema_setup(owner_client, monkeypatch, demo, db, broker):
    monkeypatch.setattr(settings, "agent_local_demo", demo)
    monkeypatch.setattr(settings, "agent_database_url", db)
    monkeypatch.setattr(settings, "redis_url", broker)
    monkeypatch.setattr(approvals, "create_engine", lambda *_a, **_k: pytest.fail("DDL"))
    r = owner_client.get("/agent/runs/nope")
    assert r.status_code == 503 and r.json()["error"]["code"] == "AGENT_DEMO_DISABLED"
    assert owner_client.get("/print/unknown.pdf").status_code == 404
    assert owner_client.post("/mock-supplier/orders").status_code == 404
    with pytest.raises(RuntimeError):
        approvals._engine()
    with pytest.raises(RuntimeError):
        graph._checkpointer()
    with pytest.raises(tools.ToolError, match="outbox"):
        tools._nest({}, None)


def test_poll_cannot_restart_failed_run(monkeypatch):
    run_id = str(uuid4())
    monkeypatch.setitem(runner._errors, run_id, "failed")
    monkeypatch.setattr(runner.threading, "Thread", lambda **kw: pytest.fail("duplicate retry"))
    runner._launch(run_id, None, automatic=True)
    assert runner._errors[run_id] == "failed"


def test_offcut_size_limit(owner_client):
    result = owner_client.post("/offcuts/classify", headers={"content-length": str(uploads._MAX_BODY + 1)})
    assert result.status_code == 413


def test_demo_must_not_use_alternate_broker(monkeypatch):
    monkeypatch.setattr(settings, "agent_local_demo", True)
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://remote.invalid:6379")
    assert not settings.local_agent_enabled()
