"""drive_raw.py trash must be recoverable: files.delete skips the Drive trash."""

import importlib.util
import json

import pytest
from conftest import SKILL


@pytest.fixture
def raw(monkeypatch, tmp_path):
    token = tmp_path / "t.json"
    token.write_text(json.dumps({"token": "placeholder"}))
    monkeypatch.setenv("DRIVE_TOKEN_PATH", str(token))
    spec = importlib.util.spec_from_file_location("drive_raw", SKILL / "scripts" / "drive_raw.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_trash_patches_trashed_and_never_deletes(raw, monkeypatch, capsys):
    calls = []

    def call(method, url, body=None, headers=None):
        calls.append((method, body, headers))
        return 200, b'{"id": "F", "trashed": true}'
    monkeypatch.setattr(raw, "_call", call)
    raw.cmd_trash("F")
    [(method, body, headers)] = calls
    assert method == "PATCH" and json.loads(body) == {"trashed": True}
    assert headers["Content-Type"] == "application/json"
    assert "trashed F" in capsys.readouterr().out


def test_trash_that_did_not_take_exits_nonzero(raw, monkeypatch):
    monkeypatch.setattr(raw, "_call", lambda *a, **k: (200, b'{"id": "F", "trashed": false}'))
    with pytest.raises(SystemExit):
        raw.cmd_trash("F")
