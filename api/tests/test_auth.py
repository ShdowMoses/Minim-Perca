from concurrent.futures import ThreadPoolExecutor
import json
from uuid import UUID, uuid4

import jwt
import psycopg
import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.auth import jwt as auth
from app.auth.jwt import _fetch_keys
from app.config import settings
from app.db.pool import ApiDatabase
from app.main import app

UID = uuid4()


def bearer(token):
    return {"Authorization": "Bearer " + token}


@pytest.fixture
def client(signing, stub_limits):
    with TestClient(app) as client:
        yield client


def denied(response, status, code):
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["request_id"] == response.headers["x-request-id"]
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["retryable"] == (status == 503)
    if status == 401:
        assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("override", [
    {"iss": "https://other.supabase.co/auth/v1"}, {"aud": "anon"}, {"aud": ["authenticated"]},
    {"role": "service_role"}, {"role": "anon"}, {"is_anonymous": True}, {"is_anonymous": 0},
    {"sub": "abc"}, {"sub": str(UUID(int=0))}, {"sub": 1}, {"exp": 1}, {"exp": []},
    {"iat": 9999999999}, {"nbf": 9999999999}, {"iat": True}, {"exp": "9999999999"},
])
def test_bad_claims(client, signing, override):
    token = signing.sign(UID, override=override)
    result = client.get("/v1/me", headers=bearer(token))
    denied(result, 401, "INVALID_TOKEN")
    assert token not in result.text


@pytest.mark.parametrize("missing", ["sub", "exp", "iat", "iss", "aud", "role", "is_anonymous"])
def test_required_claims(client, signing, missing):
    token = signing.sign(UID, remove=[missing])
    denied(client.get("/v1/me", headers=bearer(token)), 401, "INVALID_TOKEN")


def test_missing_ambiguous_and_unsafe_headers(client, signing):
    token = signing.sign(UID)
    for headers in [{}, {"Authorization": "Basic abc"}, [("Authorization", "Bearer " + token)] * 2]:
        denied(client.get("/v1/me", headers=headers), 401, "UNAUTHORIZED")
    for bad in ["abc", "x.y.z", "a" * 8193, jwt.encode({}, key=None, algorithm="none"),
                jwt.encode({}, b"x"*32, algorithm="HS256", headers={"kid": "test"}),
                signing.sign(UID, headers={"jku": "https://other.example/keys"}),
                signing.sign(UID, headers={"kid": ""})]:
        denied(client.get("/v1/me", headers=bearer(bad)), 401, "INVALID_TOKEN")
    assert not signing.calls


def test_wrong_signature_and_unknown_key(client, signing):
    forged = signing.sign(UID, signer=ec.generate_private_key(ec.SECP256R1()))
    denied(client.get("/v1/me", headers=bearer(forged)), 401, "INVALID_TOKEN")
    for i in range(10):
        token = signing.sign(UID, headers={"kid": str(i)})
        denied(client.get("/v1/me", headers=bearer(token)), 401, "INVALID_TOKEN")
    assert len(signing.calls) == 1


def test_parallel_cache_rotation_expiry_and_failure(signing, monkeypatch):
    now = 100
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    verifier = auth.TokenVerifier(signing.origin)
    token = signing.sign(UID)
    with ThreadPoolExecutor(max_workers=8) as workers:
        assert list(workers.map(verifier.verify, [token]*24)) == [UID]*24
    assert len(signing.calls) == 1
    now += 11
    signing.key["kid"] = "rotated"
    new_token = signing.sign(UID, headers={"kid": "rotated"})
    assert verifier.verify(new_token) == UID
    with pytest.raises(jwt.InvalidTokenError):
        verifier.verify(token)
    assert len(signing.calls) == 2
    now += 301
    signing.key["crv"] = "P-384"
    for _ in range(2):
        with pytest.raises(auth.AuthUnavailable):
            verifier.verify(new_token)
    assert len(signing.calls) == 3


@pytest.mark.parametrize("document", [None, {}, {"keys": []}, {"keys": ["bad"]},
                                      {"keys": [{"kty": "oct", "alg": "HS256"}]}])
def test_invalid_jwks(client, signing, monkeypatch, document):
    monkeypatch.setattr(auth, "_fetch_keys", lambda url: document)
    denied(client.get("/v1/me", headers=bearer(signing.sign(UID))), 503, "AUTH_UNAVAILABLE")


def test_outage_and_no_db(client, signing, monkeypatch):
    headers = bearer(signing.sign(UID))
    denied(client.get("/v1/me", headers=headers), 503, "DATABASE_UNAVAILABLE")

    class Broken:
        def transaction(self, subject):
            raise psycopg.OperationalError("private credentials")

    monkeypatch.setattr(app.state, "db", Broken())
    result = client.get("/v1/me", headers=headers)
    denied(result, 503, "DATABASE_UNAVAILABLE")
    assert "private" not in result.text

    def timeout(url):
        raise requests.Timeout("private details")

    monkeypatch.setattr(app.state, "verifier", auth.TokenVerifier(signing.origin))
    monkeypatch.setattr(auth, "_fetch_keys", timeout)
    result = client.get("/v1/me", headers=headers)
    denied(result, 503, "AUTH_UNAVAILABLE")
    assert "private" not in result.text


def test_missing_auth_configuration(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", "")
    with TestClient(app) as client:
        denied(client.get("/v1/me", headers=bearer("a.b.c")), 503, "AUTH_UNAVAILABLE")


def test_wrong_project_and_invalid_origin():
    for origin in ["http://x.supabase.co", "https://x.supabase.co.example", "https://u@x.supabase.co"]:
        with pytest.raises(ValueError):
            auth.TokenVerifier(origin)
    db = ApiDatabase("postgresql://mp_api_login.fixture:dummy@aws.pooler.supabase.com:5432/"
                     "postgres?sslmode=verify-full&sslrootcert=local.pem")
    db.check_project("https://fixture.supabase.co")
    with pytest.raises(ValueError):
        db.check_project("https://other.supabase.co")


@pytest.mark.parametrize("status,body", [
    (200, None), (302, b"redirect"), (500, b"private"),
    (200, b"x" * 65537), (200, b"{invalid"),
])
def test_jwks_http_transport(client, signing, monkeypatch, status, body):
    calls = []

    def get(session, url, **kwargs):
        assert url == signing.origin + "/auth/v1/.well-known/jwks.json"
        assert session.trust_env is False and session.verify is True
        assert kwargs == {"timeout": (2, 3), "allow_redirects": False, "stream": True}
        calls.append(url)
        result = requests.Response()
        result.status_code = status
        result._content = body if body is not None else json.dumps({"keys": [signing.key]}).encode()
        result._content_consumed = True
        return result

    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setattr(auth, "_fetch_keys", _fetch_keys)
    result = client.get("/v1/me", headers=bearer(signing.sign(UID)))
    # Tanpa DB, dokumen yang valid lolos tahap autentikasi dan mencapai pemeriksaan DB.
    denied(result, 503, "DATABASE_UNAVAILABLE" if body is None else "AUTH_UNAVAILABLE")
    assert len(calls) == 1


@pytest.mark.parametrize("problem", ["duplicate", "private", "malformed"])
def test_reject_invalid_public_key_set(signing, problem):
    key = signing.key
    documents = {"duplicate": [key, key], "private": [dict(key, d="private")],
                 "malformed": [dict(key, x=None)]}
    with pytest.raises(auth.AuthUnavailable):
        auth._parse_keys({"keys": documents[problem]})


def test_invalid_token_never_checks_out_connection(client, signing, monkeypatch):
    class ForbiddenDatabase:
        def transaction(self, uid):
            pytest.fail("Checkout sebelum autentikasi")

    monkeypatch.setattr(app.state, "db", ForbiddenDatabase())
    token = signing.sign(UID, override={"role": "service_role"})
    denied(client.get("/v1/me", headers=bearer(token)), 401, "INVALID_TOKEN")
    assert client.get("/openapi.json").json()["paths"]["/v1/me"]["get"]["security"] == [
        {"HTTPBearer": []}
    ]
