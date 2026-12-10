"""Zone mapping and path policy (design §3, §4.2, §4.3).

Zones are permission labels over the ``hermes-artifacts/`` tree:

    zone         folder it is rooted at        paths agents may touch
    ----------   ---------------------------   --------------------------------------
    exports      hermes-artifacts/             {project}/{exports,models,renders}/...
    experiments  hermes-artifacts/             {project}/experiments/...
    inputs       hermes-artifacts/             {project}/inputs/...
    shared       hermes-artifacts/shared/      anything (read-only)
    temp         hermes-artifacts/temp/        anything

``configs/`` is not a zone: agents have no access to it.
"""

import json
import os
from pathlib import Path

ZONE_PERMISSIONS = {
    "exports": "full",       # read, write, delete
    "experiments": "full",   # read, write, delete (volatile, safe to prune)
    "shared": "readonly",    # read and search, no write
    "inputs": "writeonly",   # create only, no read or delete
    "temp": "full",          # read, write, delete (ephemeral)
}

PERM_READ = {"full", "readonly"}
PERM_WRITE = {"full", "writeonly"}
PERM_DELETE = {"full"}

# Folder IDs the map may hold besides the zones themselves.
EXTRA_KEYS = ("root", "configs")

# Project-scoped zones: which {project}/<sub>/ folders each one may reach.
PROJECT_ZONE_SUBDIRS = {
    "exports": ("exports", "models", "renders"),
    "experiments": ("experiments",),
    "inputs": ("inputs",),
}

# Per-project template (design §3).
PROJECT_SUBDIRS = ("models", "renders", "exports", "inputs", "experiments")

# Top-level names under hermes-artifacts/ that are never project names.
RESERVED_TOP_LEVEL = ("configs", "shared", "temp")


def default_zone_map_path() -> Path:
    env = os.environ.get("DRIVE_ZONE_MAP")
    if env:
        return Path(env)
    home = os.environ.get("HERMES_HOME", "").strip()
    base = Path(home) if home else Path.home() / ".hermes"
    return base / "drive-zone-map.json"


class ZoneConfig:
    """Maps zone names to Drive folder IDs and enforces zone path policy."""

    def __init__(self, zone_map_path: str | None = None):
        self._path = Path(zone_map_path) if zone_map_path else default_zone_map_path()
        self._zones: dict[str, str] = {}
        self._loaded = False

    @property
    def path(self) -> Path:
        return self._path

    # ---- persistence ----

    def load(self) -> None:
        self._zones = {}
        if self._path.exists():
            raw = json.loads(self._path.read_text())
            for key, value in raw.items():
                if key.startswith("_"):
                    continue
                if isinstance(value, dict):
                    value = value.get("folder_id", "")
                if value:
                    self._zones[key] = value
        self._loaded = True

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self.load()

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._zones, indent=2) + "\n")

    @staticmethod
    def _check_key(key: str) -> None:
        if key not in ZONE_PERMISSIONS and key not in EXTRA_KEYS:
            valid = list(ZONE_PERMISSIONS) + list(EXTRA_KEYS)
            raise ValueError(f"Unknown zone: {key}. Valid zones: {valid}")

    def get_folder_id(self, zone: str) -> str | None:
        self._ensure_loaded()
        return self._zones.get(zone) or None

    def set_folder_id(self, zone: str, folder_id: str) -> None:
        self.update({zone: folder_id})

    def update(self, mapping: dict[str, str]) -> None:
        for key in mapping:
            self._check_key(key)
        self._ensure_loaded()
        self._zones.update(mapping)
        self.save()

    def remove_folder_id(self, zone: str) -> None:
        self._check_key(zone)
        self._ensure_loaded()
        if self._zones.pop(zone, None) is not None:
            self.save()

    def list_zones(self) -> dict[str, str]:
        self._ensure_loaded()
        return dict(self._zones)

    # ---- permissions ----

    def get_permission(self, zone: str) -> str:
        if zone not in ZONE_PERMISSIONS:
            raise ValueError(f"Unknown zone: {zone}. Valid zones: {list(ZONE_PERMISSIONS)}")
        return ZONE_PERMISSIONS[zone]

    def allow_read(self, zone: str) -> bool:
        return self.get_permission(zone) in PERM_READ

    def allow_write(self, zone: str) -> bool:
        return self.get_permission(zone) in PERM_WRITE

    def allow_delete(self, zone: str) -> bool:
        return self.get_permission(zone) in PERM_DELETE

    # ---- path policy ----

    def split_path(self, zone: str, path: str) -> list[str]:
        """Split a zone-relative path into segments below the zone's folder.

        Raises PermissionError when the path escapes the zone.
        """
        self.get_permission(zone)
        parts = [p for p in (path or "").split("/") if p and p != "."]
        if ".." in parts:
            raise PermissionError(f"Path '{path}' may not contain '..'")

        if zone in PROJECT_ZONE_SUBDIRS:
            allowed = PROJECT_ZONE_SUBDIRS[zone]
            if (
                len(parts) < 2
                or parts[0] in RESERVED_TOP_LEVEL
                or parts[1] not in allowed
            ):
                raise PermissionError(
                    f"Path '{path}' is outside zone '{zone}': expected "
                    f"<project>/{{{','.join(allowed)}}}/..."
                )
            return parts

        # shared / temp: tolerate a leading "<zone>/" prefix (design §5.1 examples).
        if parts and parts[0] == zone:
            parts = parts[1:]
        return parts
