"""Tests for auth module (reuses the Hermes Google Workspace token)."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from drive_skill.auth import DRIVE_SCOPE, DriveAuth


@pytest.fixture
def token_path(tmp_path):
    return tmp_path / "google_token.json"


def _write_token(path: Path, scopes):
    path.write_text(json.dumps({
        "type": "authorized_user",
        "client_id": "cid",
        "client_secret": "csecret",
        "refresh_token": "rt",
        "token": "at",
        "expiry": "2999-01-01T00:00:00Z",
        "scopes": scopes,
    }))


def test_default_token_path_is_workspace_token(monkeypatch, tmp_path):
    monkeypatch.delenv("DRIVE_TOKEN_PATH", raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert DriveAuth().token_path == tmp_path / "google_token.json"


def test_default_token_path_without_hermes_home(monkeypatch):
    monkeypatch.delenv("DRIVE_TOKEN_PATH", raising=False)
    monkeypatch.delenv("HERMES_HOME", raising=False)
    assert DriveAuth().token_path == Path.home() / ".hermes" / "google_token.json"


def test_env_var_token_path(monkeypatch, tmp_path):
    monkeypatch.setenv("DRIVE_TOKEN_PATH", str(tmp_path / "t.json"))
    assert DriveAuth().token_path == tmp_path / "t.json"


def test_drive_scope_is_full_drive():
    assert DRIVE_SCOPE == "https://www.googleapis.com/auth/drive"


def test_no_token_file_returns_none(token_path):
    assert DriveAuth(token_path=str(token_path)).get_credentials() is None


def test_loads_valid_token(token_path):
    _write_token(token_path, [DRIVE_SCOPE])
    creds = DriveAuth(token_path=str(token_path)).get_credentials()
    assert creds is not None and creds.valid


def test_token_without_drive_scope_is_rejected(token_path):
    _write_token(token_path, ["https://www.googleapis.com/auth/gmail.readonly"])
    with pytest.raises(PermissionError, match="drive scope"):
        DriveAuth(token_path=str(token_path)).get_credentials()


def test_cached_credentials_returned(token_path):
    auth = DriveAuth(token_path=str(token_path))
    cached = MagicMock(valid=True)
    auth._creds = cached
    assert auth.get_credentials() is cached


def test_status_reports_missing_token(token_path):
    status = DriveAuth(token_path=str(token_path)).status()
    assert status["authenticated"] is False
    assert str(token_path) in status["token_path"]
