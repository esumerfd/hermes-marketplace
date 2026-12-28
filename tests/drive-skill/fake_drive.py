"""In-memory fake of the subset of the Drive v3 service DriveClient uses."""

import itertools
import re

FOLDER = "application/vnd.google-apps.folder"

_PARENT_RE = re.compile(r"'((?:[^'\\]|\\.)*)' in parents")
_NAME_RE = re.compile(r"name = '((?:[^'\\]|\\.)*)'")
_CONTAINS_RE = re.compile(r"name contains '((?:[^'\\]|\\.)*)'")
_MIME_RE = re.compile(r"mimeType = '([^']*)'")


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", r"\1", s)


class _Req:
    def __init__(self, fn, log, kind):
        self._fn = fn
        self._log = log
        self.kind = kind
        self._done = False

    def execute(self, num_retries=0):
        self._log.append((self.kind, num_retries))
        return self._fn()

    def next_chunk(self, num_retries=0):
        self._log.append((self.kind + ".chunk", num_retries))
        return None, self._fn()


class FakeDrive:
    def __init__(self, page_size=100):
        self.items = {"root": {"id": "root", "name": "My Drive", "mimeType": FOLDER, "parents": []}}
        self.content: dict[str, bytes] = {}
        self.uploads: list[dict] = []  # media_body metadata of each upload
        self.calls: list[tuple] = []
        self.page_size = page_size
        self.now = "2026-12-01T00:00:00.000Z"
        self.quota = {"limit": "1000", "usage": "100"}
        self._ids = itertools.count(1)

    # ---- helpers for tests ----

    def add(self, name, parent, folder=False, data=b"", modified=None):
        fid = f"id{next(self._ids)}"
        self.items[fid] = {
            "id": fid, "name": name, "parents": [parent],
            "mimeType": FOLDER if folder else "application/octet-stream",
            "modifiedTime": modified or self.now, "trashed": False,
        }
        if not folder:
            self.content[fid] = data
            self.items[fid]["size"] = str(len(data))
        return fid

    def live(self):
        return {k: v for k, v in self.items.items() if not v.get("trashed") and k != "root"}

    def find(self, *names, parent="root"):
        """Return the id at parent/names..., or None."""
        cur = parent
        for n in names:
            match = [i for i, v in self.live().items() if v["name"] == n and cur in v["parents"]]
            if not match:
                return None
            cur = match[0]
        return cur

    # ---- service surface ----

    def files(self):
        return self

    def about(self):
        return self

    def get(self, fileId=None, fields=None, **kw):
        if fileId is None:  # about().get()
            return _Req(lambda: {"storageQuota": dict(self.quota)}, self.calls, "about.get")
        return _Req(lambda: dict(self.items[fileId]), self.calls, "get")

    def list(self, q="", pageSize=100, pageToken=None, fields=None, spaces=None, **kw):
        def run():
            hits = [v for v in self.live().values() if self._match(q, v)]
            hits.sort(key=lambda v: v["id"])
            limit = min(pageSize, self.page_size)
            start = int(pageToken or 0)
            page = hits[start:start + limit]
            out = {"files": [dict(v) for v in page]}
            if start + limit < len(hits):
                out["nextPageToken"] = str(start + limit)
            return out
        return _Req(run, self.calls, "list")

    def _match(self, q, v):
        m = _PARENT_RE.search(q)
        if m and _unescape(m.group(1)) not in v["parents"]:
            return False
        m = _NAME_RE.search(q)
        if m and v["name"] != _unescape(m.group(1)):
            return False
        m = _CONTAINS_RE.search(q)
        if m and _unescape(m.group(1)).lower() not in v["name"].lower():
            return False
        mimes = _MIME_RE.findall(q)
        return not mimes or v["mimeType"] in mimes

    def _media(self, media_body):
        size = media_body.size()
        self.uploads.append({"resumable": media_body.resumable(), "chunksize": media_body.chunksize(),
                             "mimetype": media_body.mimetype()})
        return media_body.getbytes(0, size)

    def create(self, body=None, media_body=None, fields=None, **kw):
        def run():
            folder = body.get("mimeType") == FOLDER
            data = self._media(media_body) if media_body else b""
            fid = self.add(body["name"], body["parents"][0], folder=folder, data=data)
            return self._view(fid)
        return _Req(run, self.calls, "create")

    def update(self, fileId=None, body=None, media_body=None, addParents=None,
               removeParents=None, fields=None, **kw):
        def run():
            item = self.items[fileId]
            item.update(body or {})
            if media_body:
                self.content[fileId] = self._media(media_body)
                item["size"] = str(len(self.content[fileId]))
            if removeParents:
                item["parents"] = [p for p in item["parents"] if p not in removeParents.split(",")]
            if addParents:
                item["parents"] = item["parents"] + addParents.split(",")
            return self._view(fileId)
        return _Req(run, self.calls, "update")

    def copy(self, fileId=None, body=None, fields=None, **kw):
        def run():
            fid = self.add(body["name"], body["parents"][0], data=self.content[fileId])
            return self._view(fid)
        return _Req(run, self.calls, "copy")

    def get_media(self, fileId=None, **kw):
        return {"fileId": fileId}

    def _view(self, fid):
        v = dict(self.items[fid])
        v["webViewLink"] = f"https://drive.google.com/file/d/{fid}/view"
        return v


class FakeDownloader:
    """Stands in for googleapiclient.http.MediaIoBaseDownload."""

    def __init__(self, drive: FakeDrive):
        self._drive = drive

    def __call__(self, fh, request, chunksize=None):
        drive = self._drive

        class _D:
            def next_chunk(self, num_retries=0):
                fh.write(drive.content[request["fileId"]])
                return None, True
        return _D()
