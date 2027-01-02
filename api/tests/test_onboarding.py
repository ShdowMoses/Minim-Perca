import json
import sys
from uuid import UUID

import pytest
from pydantic import ValidationError

from scripts import onboard_owner as operator


@pytest.mark.parametrize("bad", [
    {"uid": str(UUID(int=0))}, {"uid": "123"}, {"workshop_name": "  "}, {"role": "owner"},
    {"width_cm": 49}, {"width_cm": 321}, {"price": 0}, {"buffer": "NaN"}, {"table_m": "Infinity"},
    {"layers": True}, {"price": 2**63}, {"allowance_cm": -1}, {"destination": ""},
])
def test_invalid_input(owner_data, bad):
    with pytest.raises(ValidationError):
        operator.OwnerInput.model_validate({**owner_data, **bad})


@pytest.mark.parametrize("login", ["postgres", "mp_api_login", "mp_jobs_login"])
def test_only_operator_login(owner_data, login, tmp_path, monkeypatch):
    monkeypatch.setattr(operator.psycopg, "connect", lambda **kwargs: pytest.fail("Unexpected DB"))
    env = tmp_path / "operator.env"
    env.write_text(f"DATABASE_OPERATOR_URL=postgresql://{login}:secret@127.0.0.1/db?sslmode=disable")
    with pytest.raises(ValueError, match="mp_operator_login"):
        operator.onboard_owner(operator.OwnerInput(**owner_data), env)


def test_default_no_io_or_fallback(owner_data, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(operator.psycopg, "connect", lambda **kwargs: pytest.fail("Unexpected DB"))
    path = tmp_path / "input.json"
    path.write_text(json.dumps(owner_data))
    monkeypatch.setattr(sys, "argv", ["operator", str(path)])
    assert operator.main() == 0
    assert "tidak dihubungi" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["operator", str(path), "--apply"])
    with pytest.raises(SystemExit):
        operator.main()
    env = tmp_path / "operator.env"
    env.write_text("DATABASE_ADMIN_URL=secret")
    monkeypatch.setattr(sys, "argv", ["operator", str(path), "--apply", "--env-file", str(env)])
    assert operator.main() == 1
    path.write_text('{"password":"secret"}')
    assert operator.main() == 2
    assert "secret" not in capsys.readouterr().out
