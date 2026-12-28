"""CLI ($DRIVE) argument parsing, JSON output and exit codes."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from drive_skill.bin import cli


@pytest.fixture
def client():
    c = MagicMock()
    c.auth.status.return_value = {"authenticated": True, "token_path": "t", "error": None}
    return c


def run(client, *argv):
    return cli.main(list(argv), client_factory=lambda args: client)


def out_json(capsys):
    return json.loads(capsys.readouterr().out)


def test_upload(client, capsys):
    client.upload.return_value = {"id": "f1"}
    assert run(client, "upload", "./a.csv", "wk-a") == 0
    client.upload.assert_called_once_with(local_path="./a.csv", path="wk-a", filename=None, non_critical=False)
    assert out_json(capsys) == {"id": "f1"}
    run(client, "upload", "a", "wk-a", "--non-critical", "-n", "b")
    client.upload.assert_called_with(local_path="a", path="wk-a", filename="b", non_critical=True)


def test_list_defaults_to_the_projects(client):
    client.list.return_value = []
    run(client, "list")
    client.list.assert_called_once_with(path="", recursive=False)
    run(client, "list", "wk-a", "--recursive")
    client.list.assert_called_with(path="wk-a", recursive=True)


def test_download(client, capsys):
    client.download.return_value = Path("/tmp/x/m.bin")
    run(client, "download", "wk-a/m.bin", "--dest", "/tmp/x")
    client.download.assert_called_once_with(path="wk-a/m.bin", dest="/tmp/x")
    assert out_json(capsys) == {"downloaded": "/tmp/x/m.bin"}


def test_mkdir_delete_copy_move(client):
    run(client, "mkdir", "wk-a/x")
    client.mkdir.assert_called_once_with(path="wk-a/x")
    run(client, "delete", "wk-a/x", "--recursive")
    client.delete.assert_called_once_with(path="wk-a/x", recursive=True)
    run(client, "copy", "wk-a/m.pt", "wk-b")
    client.copy.assert_called_once_with(src_path="wk-a/m.pt", dest_path="wk-b")
    run(client, "move", "wk-a/m.pt", "wk-b")
    client.move.assert_called_once_with(src_path="wk-a/m.pt", dest_path="wk-b")


def test_search(client):
    client.search.return_value = []
    run(client, "search", "quarterly report", "--max", "5", "--mime", "application/pdf,image/png")
    client.search.assert_called_once_with(query="quarterly report", max_results=5,
                                          mime_types=["application/pdf", "image/png"])


def test_quota(client, capsys):
    client.quota.return_value = {"usage": 1, "limit": 10, "remaining_pct": 90.0, "low": False}
    run(client, "quota")
    assert out_json(capsys)["DRIVE_QUOTA_REMAINING"] == 90.0
    run(client, "quota", "--env")
    assert capsys.readouterr().out.strip() == "export DRIVE_QUOTA_REMAINING=90.0"


@pytest.mark.parametrize("argv", [
    ["prune"], ["bootstrap"], ["init-project", "x"], ["init-zone", "root", "x"], ["list-zones"],
    ["list", "wk-a", "--zone", "exports"],
])
def test_zone_commands_and_flags_are_gone(client, argv):
    with pytest.raises(SystemExit):
        run(client, *argv)


def test_auth_status_unauthenticated_exits_1(client, capsys):
    client.auth.status.return_value = {"authenticated": False, "token_path": "t", "error": None}
    assert run(client, "auth-status") == 1
    assert out_json(capsys)["authenticated"] is False


@pytest.mark.parametrize("exc,code", [
    (PermissionError("nope"), 13), (FileNotFoundError("gone"), 2), (FileExistsError("dup"), 17),
    (ValueError("bad"), 64), (OSError("not empty"), 1),
])
def test_errors_map_to_exit_codes_with_json_on_stderr(client, capsys, exc, code):
    client.list.side_effect = exc
    assert run(client, "list", "x") == code
    err = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert err["error"] == type(exc).__name__
    assert str(exc) in err["message"]


def test_no_command_prints_help(client):
    assert run(client) == 1
