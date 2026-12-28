"""hermes-artifacts/<project>/<files>: root lookup and path policy."""

import json

import pytest
from drive_skill.layout import ArtifactRoot, split_path


def test_root_id_comes_from_the_map_and_other_keys_are_ignored(tmp_path):
    f = tmp_path / "m.json"
    f.write_text(json.dumps({"root": "ROOT", "exports": "retired"}))
    assert ArtifactRoot(str(f)).folder_id() == "ROOT"


def test_missing_root_is_an_actionable_error(tmp_path):
    with pytest.raises(ValueError, match="root"):
        ArtifactRoot(str(tmp_path / "none.json")).folder_id()


def test_default_map_path(monkeypatch, tmp_path):
    monkeypatch.delenv("DRIVE_ZONE_MAP", raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert ArtifactRoot().path == tmp_path / "drive-zone-map.json"
    monkeypatch.setenv("DRIVE_ZONE_MAP", str(tmp_path / "x.json"))
    assert ArtifactRoot().path == tmp_path / "x.json"


@pytest.mark.parametrize("path,parts", [
    ("", []),
    ("wk-a", ["wk-a"]),
    ("wk-a/", ["wk-a"]),
    ("/wk-a//any/depth/./f.txt", ["wk-a", "any", "depth", "f.txt"]),
    ("hermes-artifacts/wk-a/f.txt", ["wk-a", "f.txt"]),
])
def test_split_path_imposes_no_subdirectories(path, parts):
    assert split_path(path) == parts


def test_split_path_rejects_dotdot():
    with pytest.raises(PermissionError, match=r"\.\."):
        split_path("wk-a/../other")


def test_split_path_enforces_minimum_depth():
    with pytest.raises(PermissionError, match="<project>"):
        split_path("", need=1)
    with pytest.raises(PermissionError, match="<project>"):
        split_path("wk-a", need=2)
