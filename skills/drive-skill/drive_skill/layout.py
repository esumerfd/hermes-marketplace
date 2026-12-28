"""Where artifacts live: hermes-artifacts/<project>/<files>.

This layer names the project folder and nothing below it: a project may define
its own subdirectories.
"""

import json
import os
from pathlib import Path

ARTIFACT_ROOT_NAME = "hermes-artifacts"


def default_root_map_path() -> Path:
    """The map file keeps its historical name; only its ``root`` key is used."""
    env = os.environ.get("DRIVE_ZONE_MAP")
    if env:
        return Path(env)
    home = os.environ.get("HERMES_HOME", "").strip()
    base = Path(home) if home else Path.home() / ".hermes"
    return base / "drive-zone-map.json"


class ArtifactRoot:
    """Drive folder ID of hermes-artifacts/."""

    def __init__(self, path: str | None = None):
        self._path = Path(path) if path else default_root_map_path()

    @property
    def path(self) -> Path:
        return self._path

    def folder_id(self) -> str:
        data = json.loads(self._path.read_text()) if self._path.exists() else {}
        if not data.get("root"):
            raise ValueError(f"No 'root' folder ID for {ARTIFACT_ROOT_NAME}/ in {self._path}")
        return data["root"]


def split_path(path: str, need: int = 0) -> list[str]:
    """Split ``<project>/...`` into segments, requiring at least `need` of them.

    A leading ``hermes-artifacts/`` is accepted. Raises PermissionError when the
    path contains ``..`` or is too shallow.
    """
    parts = [p for p in (path or "").split("/") if p and p != "."]
    if ".." in parts:
        raise PermissionError(f"Path '{path}' may not contain '..'")
    if parts and parts[0] == ARTIFACT_ROOT_NAME:
        parts = parts[1:]
    if len(parts) < need:
        want = "<project>" if need == 1 else "<project>/<file or folder>"
        raise PermissionError(f"Path '{path}' is too shallow: expected {want}")
    return parts
