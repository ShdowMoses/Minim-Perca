from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis

from app.config import Settings, settings
from app.main import app
from app.rate_limit import RateLimiter


@pytest.mark.parametrize("invalid", ["0", "-2", "", "bad", "2.5"])
def test_limit_must_be_positive(invalid, monkeypatch):
    monkeypatch.setenv("RATE_PARSE_PER_MINUTE", invalid)
    with pytest.raises(ValueError, match="RATE_PARSE_PER_MINUTE"):
        Settings()


def test_atomic_across_clients_and_expiry(redis_url):
    uid = str(uuid4())
    key = "mp:rate:v1:parse:" + sha256(uid.encode()).hexdigest()
    clients = [RateLimiter(redis_url), RateLimiter(redis_url)]
    try:
        def consume(i):
            return clients[i % 2].consume("parse", uid, 5)

        with ThreadPoolExecutor(max_workers=12) as workers:
            waits = list(workers.map(consume, range(40)))
        assert waits.count(0) == 5
        assert all(1 <= w <= 60 for w in waits if w)
        assert clients[1].consume("me", uid, 60) == 0
        assert clients[0].consume("parse", str(uuid4()), 5) == 0
        with Redis.from_url(redis_url) as db:
            assert 0 < db.pttl(key) <= 60000
            # Perpendek TTL hanya dalam container sementara.
            db.pexpire(key, 800)
            assert consume(1) == 1
            assert db.pttl(key) <= 800
            time.sleep(.9)
            assert consume(0) == 0
            assert 0 < db.pttl(key) <= 60000
    finally:
        for limiter in clients:
            limiter.close()


def test_auth_failure_bucket_across_routes(redis_url, signing, monkeypatch):
    monkeypatch.setattr(settings, "redis_url", redis_url)
    with TestClient(app, client=("192.0.2.1", 1234)) as client:
        for i in range(20):
            headers = {"X-Forwarded-For": f"192.0.2.{30 + i}"}
            if i % 2:
                headers["Authorization"] = "Bearer invalid"
            assert client.get("/v1/me", headers=headers).status_code == 401
        result = client.post("/orders/parse", headers={"Origin": "http://localhost:3000"})
        assert result.status_code == 429
        assert 1 <= int(result.headers["retry-after"]) <= 60
        assert "Retry-After" in result.headers["access-control-expose-headers"]
        assert result.json()["error"]["code"] == "RATE_LIMITED"
        # JWT benar tidak terkena kuota IP gagal. DB sengaja tidak dikonfigurasi.
        token = signing.sign(uuid4())
        result = client.get("/v1/me", headers={"Authorization": "Bearer " + token})
        assert result.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    with TestClient(app, client=("192.0.2.2", 1234)) as client:
        assert client.get("/v1/me").status_code == 401


def test_profile_quota_follows_account_not_token(redis_url, signing, monkeypatch):
    monkeypatch.setattr(settings, "redis_url", redis_url)
    uid = uuid4()
    with TestClient(app) as client:
        def get(user):
            return client.get("/v1/me", headers={"Authorization": "Bearer " + signing.sign(user)})

        for _ in range(60):
            assert get(uid).json()["error"]["code"] == "DATABASE_UNAVAILABLE"
        assert get(uid).status_code == 429
        assert get(uuid4()).json()["error"]["code"] == "DATABASE_UNAVAILABLE"
