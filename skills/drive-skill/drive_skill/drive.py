"""Google Drive artifact store operations on hermes-artifacts/<project>/<files>."""

import logging
from pathlib import Path

from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from drive_skill.auth import DriveAuth
from drive_skill.layout import ARTIFACT_ROOT_NAME, ArtifactRoot, split_path
from drive_skill.ratelimit import TokenBucket

logger = logging.getLogger(__name__)

FOLDER = "application/vnd.google-apps.folder"
GOOGLE_NATIVE_PREFIX = "application/vnd.google-apps."
FIELDS = "id, name, mimeType, size, modifiedTime, parents, webViewLink"
LIST_FIELDS = f"nextPageToken, files({FIELDS})"
RETRIES = 5  # googleapiclient retries 429/5xx/rate-limit 403 with exponential backoff
MB = 1024 * 1024

Items = list[dict]   # aliases: DriveClient.list shadows the builtin in class scope
Parts = list[str]


def _esc(value: str) -> str:
    """Escape a value for a Drive query string literal."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _is_404(exc: HttpError) -> bool:
    return getattr(getattr(exc, "resp", None), "status", None) == 404


def _is_folder(item: dict) -> bool:
    return item.get("mimeType") == FOLDER


class DriveClient:
    SIMPLE_UPLOAD_LIMIT = 10 * MB   # below: one request
    LARGE_UPLOAD_LIMIT = 500 * MB   # above: bigger resumable chunks
    LOW_QUOTA_PCT = 10.0

    def __init__(self, token_path: str | None = None, root_map_path: str | None = None, *,
                 service=None, limiter=None, downloader=None):
        self._auth = DriveAuth(token_path)
        self._root = ArtifactRoot(root_map_path)
        self._service = service
        self._limiter = limiter or TokenBucket()
        self._downloader = downloader or MediaIoBaseDownload

    @property
    def auth(self) -> DriveAuth:
        return self._auth

    @property
    def service(self):
        if self._service is None:
            creds = self._auth.get_credentials()
            if creds is None:
                raise PermissionError(
                    f"No valid Google OAuth token at {self._auth.token_path}. Report this to the "
                    "user; do not create or refresh token files."
                )
            from googleapiclient.discovery import build
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    # ---- low-level helpers ----

    def _exec(self, request):
        self._limiter.acquire()
        return request.execute(num_retries=RETRIES)

    def _get(self, file_id: str) -> dict:
        return self._exec(self.service.files().get(
            fileId=file_id, fields="id, name, size, parents, trashed", supportsAllDrives=True))

    def _verify(self, file_id: str, **expected) -> None:
        """Read an item back: Drive has answered 200 to writes that changed nothing."""
        got = self._get(file_id)
        want = {"trashed": False, **expected}
        have = {
            "trashed": bool(got.get("trashed")),
            "name": got.get("name"),
            "parent": (got.get("parents") or [None])[0],
            "size": int(got.get("size", -1)),
        }
        wrong = {k: f"{have[k]!r}, expected {v!r}" for k, v in want.items() if have[k] != v}
        if wrong:
            raise OSError(f"Write verification failed for {file_id}: {wrong}")

    def _root_id(self) -> str:
        """The hermes-artifacts/ folder ID, failing closed when it is not live.

        A trashed root answers writes with 200 while landing them in a subtree
        the Drive UI hides (observed 2026-12-27); a re-trashed one 404s instead.
        """
        folder_id = self._root.folder_id()
        where = f"{ARTIFACT_ROOT_NAME}/ folder {folder_id} (from {self._root.path})"
        try:
            meta = self._get(folder_id)
        except HttpError as exc:
            if _is_404(exc):
                raise ValueError(f"{where} is not visible (404: trashed or deleted)") from exc
            raise
        if meta.get("trashed"):
            raise ValueError(f"{where} is in the Drive trash")
        return folder_id

    def _children(self, parent_id: str, name: str | None = None, folders_only: bool = False) -> Items:
        q = f"'{_esc(parent_id)}' in parents and trashed = false"
        if name is not None:
            q += f" and name = '{_esc(name)}'"
        if folders_only:
            q += f" and mimeType = '{FOLDER}'"
        items, token = [], None
        while True:
            page = self._exec(self.service.files().list(
                q=q, spaces="drive", fields=LIST_FIELDS, pageSize=1000, pageToken=token,
            ))
            items.extend(page.get("files", []))
            token = page.get("nextPageToken")
            if not token:
                return items

    def _child(self, parent_id: str, name: str, folders_only: bool = False) -> dict | None:
        hits = self._children(parent_id, name=name, folders_only=folders_only)
        return hits[0] if hits else None

    def _ensure_folder(self, parent_id: str, name: str) -> str:
        existing = self._child(parent_id, name, folders_only=True)
        if existing:
            return existing["id"]
        created = self._exec(self.service.files().create(
            body={"name": name, "mimeType": FOLDER, "parents": [parent_id]}, fields=FIELDS,
        ))
        self._verify(created["id"], name=name, parent=parent_id)
        logger.info("Created folder %s (%s)", name, created["id"])
        return created["id"]

    def _walk(self, parts: Parts, create: bool = False) -> str:
        folder_id = self._root_id()
        for i, part in enumerate(parts):
            if create:
                folder_id = self._ensure_folder(folder_id, part)
                continue
            child = self._child(folder_id, part, folders_only=True)
            if not child:
                raise FileNotFoundError(f"Folder '{'/'.join(parts[:i + 1])}' not found")
            folder_id = child["id"]
        return folder_id

    def _lookup(self, parts: Parts) -> dict:
        if not parts:
            return {"id": self._root_id(), "name": "", "mimeType": FOLDER}
        item = self._child(self._walk(parts[:-1]), parts[-1])
        if not item:
            raise FileNotFoundError(f"'{'/'.join(parts)}' not found")
        return item

    def _chunk_size(self, size: int) -> int:
        return 32 * MB if size > self.LARGE_UPLOAD_LIMIT else 8 * MB

    @staticmethod
    def _guess_mimetype(filename: str) -> str:
        from mimetypes import guess_type
        return guess_type(filename)[0] or "application/octet-stream"

    def _send_media(self, request, media) -> dict:
        if not media.resumable():
            return self._exec(request)
        response = None
        while response is None:
            self._limiter.acquire()
            status, response = request.next_chunk(num_retries=RETRIES)
            if status:
                logger.info("Uploaded %d%%", int(status.progress() * 100))
        return response

    def _put(self, folder_id: str, name: str, fh, size: int) -> dict:
        """Create or replace file `name` in `folder_id` with the contents of `fh`."""
        existing = self._child(folder_id, name)
        if existing and _is_folder(existing):
            raise IsADirectoryError(f"'{name}' is a folder")
        mimetype = self._guess_mimetype(name)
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
        result = self._send_media(request, media)
        self._verify(result["id"], name=name, parent=folder_id, size=size)
        return result

    # ---- public API ----

    def upload(self, local_path: str, path: str, filename: str | None = None,
               non_critical: bool = False) -> dict:
        """Upload a local file into the folder `path` (`<project>[/...]`, created as needed).

        A file with the same name is replaced (Drive keeps the old revision).
        """
        parts = split_path(path, need=1)
        local = Path(local_path)
        if not local.is_file():
            raise FileNotFoundError(f"Local file not found: {local_path}")
        name = filename or local.name
        if len(parts) > 1 and parts[-1] == name:
            raise ValueError(f"'{path}' must be the destination folder, not the file; use --filename to rename")

        if non_critical:
            quota = self.quota()
            if quota["low"]:
                logger.warning("Quota low (%.1f%% left); skipping non-critical upload", quota["remaining_pct"])
                return {"skipped": True, "reason": "quota_low", "remaining_pct": quota["remaining_pct"]}

        folder_id = self._walk(parts, create=True)
        size = local.stat().st_size
        logger.info("Uploading %s (%s bytes) to %s/%s", local, f"{size:,}", "/".join(parts), name)
        with open(local, "rb") as fh:
            return self._put(folder_id, name, fh, size)

    def download(self, path: str, dest: str = ".") -> Path:
        """Download a file or folder (recursively) into the local `dest` directory."""
        item = self._lookup(split_path(path, need=1))
        dest_dir = Path(dest)
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = dest_dir / item["name"]
        if _is_folder(item):
            self._download_folder(item["id"], target)
            return target
        return self._download_file(item, target)

    def _download_file(self, item: dict, target: Path) -> Path:
        if item.get("mimeType", "").startswith(GOOGLE_NATIVE_PREFIX):
            logger.warning("Skipping Google-native document %s (export it from Drive instead)", item["name"])
            return target
        partial = target.with_name(target.name + ".part")
        with open(partial, "wb") as fh:
            downloader = self._downloader(fh, self.service.files().get_media(fileId=item["id"]),
                                          chunksize=8 * MB)
            done = False
            while not done:
                self._limiter.acquire()
                _, done = downloader.next_chunk(num_retries=RETRIES)
        partial.replace(target)
        logger.info("Downloaded %s", target)
        return target

    def _download_folder(self, folder_id: str, target: Path) -> None:
        target.mkdir(parents=True, exist_ok=True)
        for child in self._children(folder_id):
            if _is_folder(child):
                self._download_folder(child["id"], target / child["name"])
            else:
                self._download_file(child, target / child["name"])

    def list(self, path: str = "", recursive: bool = False) -> Items:
        """List a path; without one, list the projects."""
        item = self._lookup(split_path(path))
        if not _is_folder(item):
            return [{**item, "path": item["name"]}]
        return self._list_tree(item["id"], "", recursive)

    def _list_tree(self, folder_id: str, prefix: str, recursive: bool) -> Items:
        out = []
        for child in self._children(folder_id):
            rel = f"{prefix}{child['name']}"
            out.append({**child, "path": rel})
            if recursive and _is_folder(child):
                out.extend(self._list_tree(child["id"], rel + "/", recursive))
        return out

    def mkdir(self, path: str) -> dict:
        parts = split_path(path, need=1)
        folder_id = self._walk(parts, create=True)
        return {"id": folder_id, "name": parts[-1], "path": "/".join(parts), "mimeType": FOLDER}

    def delete(self, path: str, recursive: bool = False) -> dict:
        """Move a file or folder inside a project to the Drive trash (recoverable for 30 days)."""
        parts = split_path(path, need=2)
        item = self._lookup(parts)
        if _is_folder(item) and not recursive and self._children(item["id"]):
            raise OSError(f"Folder '{path}' is not empty; pass --recursive to delete it")
        self._exec(self.service.files().update(fileId=item["id"], body={"trashed": True}, fields="id"))
        try:
            self._verify(item["id"], trashed=True)
        except HttpError as exc:
            if not _is_404(exc):  # 404: already gone from view
                raise
        logger.info("Trashed %s", path)
        return {"id": item["id"], "path": "/".join(parts), "trashed": True}

    def copy(self, src_path: str, dest_path: str) -> dict:
        """Copy a file or folder (recursively) into the `dest_path` folder."""
        src, dest = split_path(src_path, need=1), split_path(dest_path, need=1)
        item = self._lookup(src)
        return self._copy_item(item, self._walk(dest, create=True))

    def _copy_item(self, item: dict, dest_id: str) -> dict:
        if _is_folder(item):
            new_id = self._ensure_folder(dest_id, item["name"])
            for child in self._children(item["id"]):
                self._copy_item(child, new_id)
            return {"id": new_id, "name": item["name"], "mimeType": FOLDER}
        self._refuse_existing(dest_id, item["name"])
        result = self._exec(self.service.files().copy(
            fileId=item["id"], body={"name": item["name"], "parents": [dest_id]}, fields=FIELDS,
        ))
        self._verify(result["id"], name=item["name"], parent=dest_id)
        return result

    def move(self, src_path: str, dest_path: str) -> dict:
        """Move a file or folder inside a project into the `dest_path` folder."""
        src, dest = split_path(src_path, need=2), split_path(dest_path, need=1)
        item = self._lookup(src)
        dest_id = self._walk(dest, create=True)
        self._refuse_existing(dest_id, item["name"])
        result = self._exec(self.service.files().update(
            fileId=item["id"], addParents=dest_id, removeParents=",".join(item.get("parents", [])),
            fields=FIELDS,
        ))
        self._verify(item["id"], name=item["name"], parent=dest_id)
        return result

    def _refuse_existing(self, folder_id: str, name: str) -> None:
        if self._child(folder_id, name):
            raise FileExistsError(f"'{name}' already exists in destination")

    def search(self, query: str, max_results: int = 10, mime_types: Parts | None = None) -> Items:
        q = f"(name contains '{_esc(query)}' or fullText contains '{_esc(query)}') and trashed = false"
        if mime_types:
            q += " and (" + " or ".join(f"mimeType = '{_esc(m)}'" for m in mime_types) + ")"
        result = self._exec(self.service.files().list(
            q=q, spaces="drive", fields=LIST_FIELDS, pageSize=max_results,
        ))
        return result.get("files", [])

    def quota(self) -> dict:
        about = self._exec(self.service.about().get(fields="storageQuota"))
        sq = about.get("storageQuota", {})
        usage = int(sq.get("usage", 0))
        limit = int(sq["limit"]) if sq.get("limit") else None
        pct = 100.0 if not limit else round(100.0 * (limit - usage) / limit, 2)
        return {"usage": usage, "limit": limit, "remaining_pct": pct, "low": pct < self.LOW_QUOTA_PCT}
