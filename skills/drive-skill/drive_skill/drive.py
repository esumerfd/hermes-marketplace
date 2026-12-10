"""Google Drive artifact store operations with zone routing (design §4, §5).

Every operation names a zone. The zone decides which folder the path is
resolved under and which operations are allowed (see zones.py).
"""

import io
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from drive_skill.auth import DriveAuth
from drive_skill.ratelimit import RateLimiter
from drive_skill.zones import (
    PROJECT_SUBDIRS,
    PROJECT_ZONE_SUBDIRS,
    RESERVED_TOP_LEVEL,
    ZoneConfig,
)

logger = logging.getLogger(__name__)

FOLDER = "application/vnd.google-apps.folder"
GOOGLE_NATIVE_PREFIX = "application/vnd.google-apps."
FIELDS = "id, name, mimeType, size, modifiedTime, parents, webViewLink"
LIST_FIELDS = f"nextPageToken, files({FIELDS})"
RETRIES = 5  # googleapiclient retries 429/5xx/rate-limit 403 with exponential backoff
MB = 1024 * 1024
ARTIFACT_ROOT_NAME = "hermes-artifacts"
SHARED_SUBDIRS = ("models", "datasets", "templates")
GUIDE_URL = "python $HERMES_HOME/skills/productivity/google-workspace/scripts/setup.py"


Items = list[dict]   # aliases: DriveClient.list shadows the builtin in class scope
Parts = list[str]


def _esc(value: str) -> str:
    """Escape a value for a Drive query string literal."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _is_folder(item: dict) -> bool:
    return item.get("mimeType") == FOLDER


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


class DriveClient:
    SIMPLE_UPLOAD_LIMIT = 10 * MB   # design §5.3: < 10 MB single request
    LARGE_UPLOAD_LIMIT = 500 * MB   # > 500 MB: bigger resumable chunks
    LOW_QUOTA_PCT = 10.0            # design §5.4

    def __init__(
        self,
        token_path: str | None = None,
        zone_map_path: str | None = None,
        *,
        service=None,
        zones: ZoneConfig | None = None,
        limiter=None,
        downloader=None,
    ):
        self._auth = DriveAuth(token_path)
        self._zones = zones or ZoneConfig(zone_map_path)
        self._service = service
        self._limiter = limiter or RateLimiter()
        self._downloader = downloader or MediaIoBaseDownload

    @property
    def auth(self) -> DriveAuth:
        return self._auth

    @property
    def zones(self) -> ZoneConfig:
        return self._zones

    @property
    def service(self):
        if self._service is None:
            creds = self._auth.get_credentials()
            if creds is None:
                raise PermissionError(
                    f"No valid Google OAuth token at {self._auth.token_path}. "
                    f"Authorize Drive with the google-workspace skill first: {GUIDE_URL}"
                )
            from googleapiclient.discovery import build
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    # ---- low-level helpers ----

    def _exec(self, request, zone: str):
        self._limiter.acquire(zone)
        return request.execute(num_retries=RETRIES)

    def _check(self, zone: str, op: str) -> None:
        allowed = {"read": self._zones.allow_read, "write": self._zones.allow_write,
                   "delete": self._zones.allow_delete}[op](zone)
        if not allowed:
            perm = self._zones.get_permission(zone)
            raise PermissionError(f"Zone '{zone}' does not allow {op} access (permission: {perm})")

    def _zone_root(self, key: str) -> str:
        folder_id = self._zones.get_folder_id(key)
        if not folder_id:
            raise ValueError(
                f"Zone '{key}' is not mapped to a Drive folder ({self._zones.path}). "
                "Run: $DRIVE bootstrap"
            )
        return folder_id

    def _children(self, parent_id: str, zone: str, name: str | None = None,
                  folders_only: bool = False) -> Items:
        q = f"'{_esc(parent_id)}' in parents and trashed = false"
        if name is not None:
            q += f" and name = '{_esc(name)}'"
        if folders_only:
            q += f" and mimeType = '{FOLDER}'"
        items, token = [], None
        while True:
            page = self._exec(self.service.files().list(
                q=q, spaces="drive", fields=LIST_FIELDS, pageSize=1000, pageToken=token,
            ), zone)
            items.extend(page.get("files", []))
            token = page.get("nextPageToken")
            if not token:
                return items

    def _child(self, parent_id: str, name: str, zone: str, folders_only=False) -> dict | None:
        hits = self._children(parent_id, zone, name=name, folders_only=folders_only)
        return hits[0] if hits else None

    def _ensure_folder(self, parent_id: str, name: str, zone: str) -> str:
        existing = self._child(parent_id, name, zone, folders_only=True)
        if existing:
            return existing["id"]
        created = self._exec(self.service.files().create(
            body={"name": name, "mimeType": FOLDER, "parents": [parent_id]}, fields=FIELDS,
        ), zone)
        logger.info("Created folder %s (%s)", name, created["id"])
        return created["id"]

    def _walk(self, zone: str, parts: Parts, create: bool = False, root_key=None) -> str:
        folder_id = self._zone_root(root_key or zone)
        for i, part in enumerate(parts):
            if create:
                folder_id = self._ensure_folder(folder_id, part, zone)
                continue
            child = self._child(folder_id, part, zone, folders_only=True)
            if not child:
                raise FileNotFoundError(f"Folder '{'/'.join(parts[:i + 1])}' not found in zone '{zone}'")
            folder_id = child["id"]
        return folder_id

    def _lookup(self, zone: str, parts: Parts) -> dict:
        if not parts:
            return {"id": self._zone_root(zone), "name": "", "mimeType": FOLDER}
        parent = self._walk(zone, parts[:-1])
        item = self._child(parent, parts[-1], zone)
        if not item:
            raise FileNotFoundError(f"'{'/'.join(parts)}' not found in zone '{zone}'")
        return item

    def _chunk_size(self, size: int) -> int:
        return 32 * MB if size > self.LARGE_UPLOAD_LIMIT else 8 * MB

    @staticmethod
    def _guess_mimetype(filename: str) -> str:
        from mimetypes import guess_type
        return guess_type(filename)[0] or "application/octet-stream"

    def _send_media(self, request, media, zone: str) -> dict:
        if not media.resumable():
            return self._exec(request, zone)
        response = None
        while response is None:
            self._limiter.acquire(zone)
            status, response = request.next_chunk(num_retries=RETRIES)
            if status:
                logger.info("Uploaded %d%%", int(status.progress() * 100))
        return response

    def _put(self, folder_id: str, name: str, fh, size: int, mimetype: str, zone: str,
             replace: bool = True) -> dict:
        """Create or replace file `name` in `folder_id` with the contents of `fh`."""
        existing = self._child(folder_id, name, zone)
        if existing and _is_folder(existing):
            raise IsADirectoryError(f"'{name}' is a folder")
        if existing and not replace:
            raise FileExistsError(f"'{name}' already exists in zone '{zone}'")
        if size < self.SIMPLE_UPLOAD_LIMIT:
            media = MediaIoBaseUpload(fh, mimetype=mimetype, resumable=False)
        else:
            media = MediaIoBaseUpload(fh, mimetype=mimetype, chunksize=self._chunk_size(size),
                                      resumable=True)
        files = self.service.files()
        if existing:
            request = files.update(fileId=existing["id"], media_body=media, fields=FIELDS)
        else:
            request = files.create(body={"name": name, "parents": [folder_id]},
                                   media_body=media, fields=FIELDS)
        return self._send_media(request, media, zone)

    def _put_bytes(self, folder_id: str, name: str, data: bytes, mimetype: str, zone: str) -> dict:
        return self._put(folder_id, name, io.BytesIO(data), len(data), mimetype, zone)

    def _trash(self, file_id: str, zone: str) -> None:
        self._exec(self.service.files().update(fileId=file_id, body={"trashed": True}, fields="id"), zone)

    # ---- public API ----

    def upload(self, local_path: str, zone: str, path: str = "", filename: str | None = None,
               non_critical: bool = False) -> dict:
        """Upload a local file into `path` (folders created as needed).

        A file with the same name is replaced (Drive keeps the old revision),
        except in the write-only inputs zone, where it is refused.
        """
        self._check(zone, "write")
        parts = self._zones.split_path(zone, path)
        local = Path(local_path)
        if not local.is_file():
            raise FileNotFoundError(f"Local file not found: {local_path}")

        if non_critical:
            quota = self.quota()
            if quota["low"]:
                logger.warning("Quota low (%.1f%% left); skipping non-critical upload", quota["remaining_pct"])
                return {"skipped": True, "reason": "quota_low", "remaining_pct": quota["remaining_pct"]}

        folder_id = self._walk(zone, parts, create=True)
        name = filename or local.name
        size = local.stat().st_size
        logger.info("Uploading %s (%s bytes) to %s:%s/%s", local, f"{size:,}", zone, "/".join(parts), name)
        with open(local, "rb") as fh:
            return self._put(folder_id, name, fh, size, self._guess_mimetype(name), zone,
                             replace=zone != "inputs")

    def download(self, drive_path: str, zone: str, dest: str = ".", filename: str | None = None) -> Path:
        """Download a file or folder (recursively) into the local `dest` directory."""
        self._check(zone, "read")
        parts = self._zones.split_path(zone, drive_path) + ([filename] if filename else [])
        item = self._lookup(zone, parts)
        dest_dir = Path(dest)
        dest_dir.mkdir(parents=True, exist_ok=True)
        if _is_folder(item):
            target = dest_dir / item["name"] if parts else dest_dir
            self._download_folder(item["id"], target, zone)
            return target
        return self._download_file(item, dest_dir / item["name"], zone)

    def _download_file(self, item: dict, target: Path, zone: str) -> Path:
        if item.get("mimeType", "").startswith(GOOGLE_NATIVE_PREFIX):
            logger.warning("Skipping Google-native document %s (export it from Drive instead)", item["name"])
            return target
        partial = target.with_name(target.name + ".part")
        with open(partial, "wb") as fh:
            downloader = self._downloader(fh, self.service.files().get_media(fileId=item["id"]),
                                          chunksize=8 * MB)
            done = False
            while not done:
                self._limiter.acquire(zone)
                _, done = downloader.next_chunk(num_retries=RETRIES)
        partial.replace(target)
        logger.info("Downloaded %s", target)
        return target

    def _download_folder(self, folder_id: str, target: Path, zone: str) -> None:
        target.mkdir(parents=True, exist_ok=True)
        for child in self._children(folder_id, zone):
            if _is_folder(child):
                self._download_folder(child["id"], target / child["name"], zone)
            else:
                self._download_file(child, target / child["name"], zone)

    def list(self, path: str, zone: str, recursive: bool = False) -> Items:
        self._check(zone, "read")
        parts = self._zones.split_path(zone, path)
        item = self._lookup(zone, parts)
        if not _is_folder(item):
            return [{**item, "path": item["name"]}]
        return self._list_tree(item["id"], zone, "", recursive)

    def _list_tree(self, folder_id: str, zone: str, prefix: str, recursive: bool) -> Items:
        out = []
        for child in self._children(folder_id, zone):
            rel = f"{prefix}{child['name']}"
            out.append({**child, "path": rel})
            if recursive and _is_folder(child):
                out.extend(self._list_tree(child["id"], zone, rel + "/", recursive))
        return out

    def mkdir(self, path: str, zone: str) -> dict:
        self._check(zone, "write")
        parts = self._zones.split_path(zone, path)
        if not parts:
            raise ValueError("mkdir needs a folder path")
        folder_id = self._walk(zone, parts, create=True)
        return {"id": folder_id, "name": parts[-1], "path": "/".join(parts), "mimeType": FOLDER}

    def delete(self, path: str, zone: str, recursive: bool = False) -> dict:
        """Move a file or folder to the Drive trash (recoverable for 30 days)."""
        self._check(zone, "delete")
        parts = self._zones.split_path(zone, path)
        min_depth = 3 if zone in PROJECT_ZONE_SUBDIRS else 1
        if len(parts) < min_depth:
            raise PermissionError(f"Refusing to delete a zone root: '{path}'")
        item = self._lookup(zone, parts)
        if _is_folder(item) and not recursive and self._children(item["id"], zone):
            raise OSError(f"Folder '{path}' is not empty; pass --recursive to delete it")
        self._trash(item["id"], zone)
        logger.info("Trashed %s:%s", zone, path)
        return {"id": item["id"], "path": "/".join(parts), "trashed": True}

    def copy(self, src_path: str, dest_path: str, from_zone: str, to_zone: str) -> dict:
        """Copy a file or folder (recursively) into the `dest_path` folder."""
        self._check(from_zone, "read")
        self._check(to_zone, "write")
        item = self._lookup(from_zone, self._zones.split_path(from_zone, src_path))
        dest_id = self._walk(to_zone, self._zones.split_path(to_zone, dest_path), create=True)
        return self._copy_item(item, dest_id, from_zone, to_zone)

    def _copy_item(self, item: dict, dest_id: str, from_zone: str, to_zone: str) -> dict:
        if _is_folder(item):
            new_id = self._ensure_folder(dest_id, item["name"], to_zone)
            for child in self._children(item["id"], from_zone):
                self._copy_item(child, new_id, from_zone, to_zone)
            return {"id": new_id, "name": item["name"], "mimeType": FOLDER}
        if self._child(dest_id, item["name"], to_zone):
            raise FileExistsError(f"'{item['name']}' already exists in destination")
        return self._exec(self.service.files().copy(
            fileId=item["id"], body={"name": item["name"], "parents": [dest_id]}, fields=FIELDS,
        ), to_zone)

    def move(self, src_path: str, dest_path: str, from_zone: str, to_zone: str) -> dict:
        """Move a file or folder into the `dest_path` folder (needs delete on the source zone)."""
        self._check(from_zone, "delete")
        self._check(to_zone, "write")
        src_parts = self._zones.split_path(from_zone, src_path)
        if not src_parts:
            raise PermissionError("Refusing to move a zone root")
        item = self._lookup(from_zone, src_parts)
        dest_id = self._walk(to_zone, self._zones.split_path(to_zone, dest_path), create=True)
        if self._child(dest_id, item["name"], to_zone):
            raise FileExistsError(f"'{item['name']}' already exists in destination")
        return self._exec(self.service.files().update(
            fileId=item["id"], addParents=dest_id, removeParents=",".join(item.get("parents", [])),
            fields=FIELDS,
        ), to_zone)

    def search(self, query: str, max_results: int = 10, mime_types: Parts | None = None) -> Items:
        q = f"(name contains '{_esc(query)}' or fullText contains '{_esc(query)}') and trashed = false"
        if mime_types:
            q += " and (" + " or ".join(f"mimeType = '{_esc(m)}'" for m in mime_types) + ")"
        result = self._exec(self.service.files().list(
            q=q, spaces="drive", fields=LIST_FIELDS, pageSize=max_results,
        ), "search")
        return result.get("files", [])

    def quota(self) -> dict:
        about = self._exec(self.service.about().get(fields="storageQuota"), "quota")
        sq = about.get("storageQuota", {})
        usage = int(sq.get("usage", 0))
        limit = int(sq["limit"]) if sq.get("limit") else None
        pct = 100.0 if not limit else round(100.0 * (limit - usage) / limit, 2)
        return {"usage": usage, "limit": limit, "remaining_pct": pct, "low": pct < self.LOW_QUOTA_PCT}

    # ---- orchestrator operations (design §3, §4.3, §4.4) ----

    def bootstrap(self, parent: str = "edward", rules_path: str | None = None) -> dict:
        """Create hermes-artifacts/ under My Drive/<parent>, upload .RULES.md, write the zone map."""
        zone = "admin"
        parent_id = "root"
        for part in [p for p in parent.split("/") if p]:
            parent_id = self._ensure_folder(parent_id, part, zone)
        root = self._ensure_folder(parent_id, ARTIFACT_ROOT_NAME, zone)
        ids = {name: self._ensure_folder(root, name, zone) for name in RESERVED_TOP_LEVEL}
        for name in SHARED_SUBDIRS:
            self._ensure_folder(ids["shared"], name, zone)

        rules = Path(rules_path) if rules_path else Path(__file__).resolve().parent / ".RULES.md"
        self._put_bytes(root, ".RULES.md", rules.read_bytes(), "text/markdown", zone)

        mapping = {
            "root": root, "configs": ids["configs"], "shared": ids["shared"], "temp": ids["temp"],
            **{z: root for z in PROJECT_ZONE_SUBDIRS},
        }
        self._zones.update(mapping)
        data = json.dumps(self._zones.list_zones(), indent=2).encode() + b"\n"
        self._put_bytes(ids["configs"], "zone-map.json", data, "application/json", zone)
        return mapping

    def init_project(self, project: str) -> dict:
        """Create the per-project folder template and its ARTIFACTS.md (design §3, §4.4)."""
        if (not project or "/" in project or project.startswith(".")
                or project in RESERVED_TOP_LEVEL):
            raise ValueError(f"Invalid project name: '{project}'")
        zone = "admin"
        proj = self._ensure_folder(self._zone_root("root"), project, zone)
        for sub in PROJECT_SUBDIRS:
            self._ensure_folder(proj, sub, zone)
        self._put_bytes(proj, "ARTIFACTS.md", _artifacts_md(project).encode(), "text/markdown", zone)
        return {"id": proj, "project": project, "subdirs": list(PROJECT_SUBDIRS)}

    def prune(self, zone: str, older_than_days: int, now: str | None = None,
              dry_run: bool = False) -> Items:
        """Trash files in experiments/ or temp/ not modified for `older_than_days`."""
        if zone not in ("experiments", "temp"):
            raise ValueError("prune only applies to experiments or temp")
        self._check(zone, "delete")
        cutoff = (_parse_time(now) if now else datetime.now(UTC)) - timedelta(days=older_than_days)

        if zone == "temp":
            targets = [(self._zone_root("temp"), "")]
        else:
            targets = []
            for proj in self._children(self._zone_root("root"), zone, folders_only=True):
                if proj["name"] in RESERVED_TOP_LEVEL:
                    continue
                exp = self._child(proj["id"], "experiments", zone, folders_only=True)
                if exp:
                    targets.append((exp["id"], f"{proj['name']}/experiments/"))

        pruned = []
        for folder_id, prefix in targets:
            for item in self._list_tree(folder_id, zone, prefix, recursive=True):
                if _is_folder(item) or _parse_time(item["modifiedTime"]) >= cutoff:
                    continue
                pruned.append({"id": item["id"], "path": item["path"], "modifiedTime": item["modifiedTime"]})
                if not dry_run:
                    self._trash(item["id"], zone)
        return pruned


def _artifacts_md(project: str) -> str:
    return f"""# {project} — artifacts

Follow `../.RULES.md` at the hermes-artifacts root.

| Folder | Zone | Holds |
|--------|------|-------|
| models/ | exports | trained models, checkpoints |
| renders/ | exports | visual outputs (Blender, etc.) |
| exports/ | exports | agent-generated files (JSON, CSV, PDF) |
| inputs/ | inputs (write-only) | raw files fed to agents |
| experiments/ | experiments | volatile trial artifacts, pruned after 30 days |

Example: `$DRIVE upload ./out.csv --zone exports --path {project}/exports/`
"""
