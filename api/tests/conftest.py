"""Konfigurasi pytest tidak boleh mengambil kredensial aplikasi."""
import contextlib
import os
import secrets
import subprocess
import time
from unittest.mock import Mock
from uuid import uuid4
from types import SimpleNamespace

import jwt
import pytest
import redis
from cryptography.hazmat.primitives.asymmetric import ec

os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["GEMINI_API_KEY"] = "dummy-test"
os.environ["AGENT_LOCAL_DEMO"] = "0"
for key in ("AGENT_DATABASE_URL", "SUPPLIER_WEBHOOK_URL", "SUPPLIER_WEBHOOK_SECRET", "PORT",
            "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND"):
    os.environ.pop(key, None)
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/0"
os.environ.pop("DATABASE_URL", None)
os.environ.pop("DATABASE_JOBS_URL", None)
os.environ.pop("DATABASE_OPERATOR_URL", None)
os.environ.pop("DATABASE_ADMIN_URL", None)
os.environ.pop("SUPABASE_URL", None)
os.environ["RATE_PARSE_PER_MINUTE"] = "5"
os.environ["RATE_ME_PER_MINUTE"] = "60"
os.environ["RATE_AUTH_FAILURES_PER_MINUTE"] = "20"
os.environ["RATE_SUPPLIERS_PER_MINUTE"] = "60"
os.environ["RATE_PROFILE_WRITES_PER_MINUTE"] = "20"


@pytest.fixture
def stub_limits(monkeypatch):
    from app import main
    limiter = Mock()
    limiter.consume.return_value = 0
    monkeypatch.setattr(main, "RateLimiter", lambda url: limiter)
    return limiter


@pytest.fixture(scope="session")
def redis_url():
    """Hanya Redis sementara. Abaikan semua URL dari mesin host."""
    if os.getenv("MP_TEST_REDIS") != "1":
        pytest.skip("Perlu Docker lokal dengan redis:7-alpine")

    def docker(*args):
        return subprocess.run(["docker", *args], capture_output=True, check=True,
                              timeout=30, text=True).stdout.strip()

    password = secrets.token_hex(24)
    cid = docker("run", "--rm", "--pull=never", "-d", "-p", "127.0.0.1::6379",
                 "--tmpfs", "/data", "redis:7-alpine", "redis-server", "--save", "",
                 "--appendonly", "no", "--requirepass", password)
    try:
        port = int(docker("port", cid, "6379/tcp").removeprefix("127.0.0.1:"))
        url = f"redis://:{password}@127.0.0.1:{port}/0"
        with redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1) as client:
            for _ in range(30):
                try:
                    if client.ping():
                        break
                except redis.RedisError:
                    time.sleep(.1)
            else:
                pytest.fail("Redis uji belum siap")
        yield url
    finally:
        docker("stop", "-t", "2", cid)


@pytest.fixture
def signing(monkeypatch):
    from app.auth import jwt as auth
    from app.config import settings

    origin = "https://fixture.supabase.co"
    monkeypatch.setattr(settings, "supabase_url", origin)
    private = ec.generate_private_key(ec.SECP256R1())
    key = jwt.algorithms.ECAlgorithm.to_jwk(private.public_key(), as_dict=True)
    key.update(kid="test", use="sig", alg="ES256")
    calls = []

    def fetch(url):
        assert url == origin + "/auth/v1/.well-known/jwks.json"
        calls.append(url)
        return {"keys": [key]}

    def sign(uid, *, override=None, remove=(), headers=None, signer=private):
        now = int(time.time())
        claims = {"sub": str(uid), "iat": now, "exp": now + 300, "iss": origin + "/auth/v1",
                  "aud": "authenticated", "role": "authenticated", "is_anonymous": False}
        claims.update(override or {})
        for field in remove:
            claims.pop(field)
        return jwt.encode(claims, signer, algorithm="ES256", headers={"kid": "test", **(headers or {})})

    monkeypatch.setattr(auth, "_fetch_keys", fetch)
    return SimpleNamespace(sign=sign, key=key, calls=calls, origin=origin)


@pytest.fixture
def owner_data():
    return dict(uid=str(uuid4()), workshop_name="Workshop Lokal", owner_name="Owner Lokal",
                allowance_cm=2, buffer=3, layers=20, table_m=10, pattern_revision="1",
                vendor="Vendor", material="cotton", width_cm=180, price=45000, destination="mock")


@pytest.fixture
def owner_client(signing, stub_limits):
    """JWT ES256 sungguhan dengan JWKS lokal dan hasil profil yang bisa diubah."""
    from fastapi.testclient import TestClient
    from app.main import app

    subject, workshop = uuid4(), uuid4()
    db = Mock()
    db.transaction.return_value = contextlib.nullcontext(db.cursor)
    db.cursor.fetchone.return_value = ("owner", workshop)
    with TestClient(app) as client:
        app.state.db = db
        client.headers["Authorization"] = "Bearer " + signing.sign(subject)
        yield client
