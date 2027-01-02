from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.coordinator import coordinator_database
from app.db.pool import ApiDatabase, CoordinatorDatabase, _connection_options
from app.main import app


URL = ("postgresql://mp_api_login.example:dummy%40pw@aws-0-test.pooler.supabase.com:5432/"
        "postgres?sslmode=verify-full&sslrootcert=C:/Users/Test/ca.crt")


def test_pooler_dsn_and_encoded_password():
    params = _connection_options(URL, "mp_api_login")
    assert params["user"] == "mp_api_login.example"
    assert params["password"] == "dummy@pw"
    assert params["sslrootcert"] == "C:/Users/Test/ca.crt"


@pytest.mark.parametrize("dsn", [
    "", "not a dsn", URL.replace("mp_api_login", "postgres"),
    URL.replace("mp_api_login", "mp_jobs_login"), URL.replace("mp_api_login", "mp_operator_login"),
    URL.replace("verify-full", "require"), URL.replace("verify-full", "disable"),
    URL.split("&")[0], URL.replace("5432", "6543"), URL + "&options=-crole%3Dpostgres",
])
def test_reject_bad_api_config_without_secrets(dsn):
    with pytest.raises(ValueError) as err:
        ApiDatabase(dsn)
    assert "dummy" not in str(err.value)


def test_coordinator_cannot_fall_back_to_api(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", URL)
    with pytest.raises(ValueError, match="DATABASE_JOBS_URL"):
        with coordinator_database():
            pytest.fail()
    with pytest.raises(ValueError, match="mp_jobs_login"):
        CoordinatorDatabase(URL)


@pytest.mark.parametrize("bad", [None, "arbitrary", UUID(int=0)])
def test_reject_missing_identity_before_checkout(bad):
    db = ApiDatabase(URL)
    with pytest.raises(ValueError, match="UUID"):
        with db.transaction(bad):
            pytest.fail()


def test_without_db_health_and_ready_are_separate(monkeypatch):
    monkeypatch.setattr(settings, "database_url", "")
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").status_code == 503


def test_readiness_does_not_leak_errors(monkeypatch):
    class Broken:
        def ready(self):
            raise psycopg.OperationalError("secret connection detail")

    monkeypatch.setattr(app.state, "db", Broken(), raising=False)
    result = TestClient(app).get("/ready")
    assert result.status_code == 503
    assert "secret" not in result.text
