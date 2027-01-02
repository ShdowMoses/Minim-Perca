"""Konfigurasi pytest tidak boleh mengambil kredensial aplikasi."""
import os
import time
from uuid import uuid4
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["GEMINI_API_KEY"] = "dummy-test"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/0"
os.environ.pop("DATABASE_URL", None)
os.environ.pop("DATABASE_JOBS_URL", None)
os.environ.pop("DATABASE_OPERATOR_URL", None)
os.environ.pop("DATABASE_ADMIN_URL", None)
os.environ.pop("SUPABASE_URL", None)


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
