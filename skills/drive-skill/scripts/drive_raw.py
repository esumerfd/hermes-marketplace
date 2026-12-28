#!/usr/bin/env python3
"""Raw Drive v3 API helper for folders outside hermes-artifacts/.

Packages the token / egress-proxy / CA boilerplate from
references/raw-api-access.md so write sessions don't re-derive it (a missing
Content-Type header on metadata POSTs silently creates "Untitled" files).

Usage:
  drive_raw.py list <folder-id>
  drive_raw.py search <query>            # e.g. "name='wk-blender'"
  drive_raw.py mkdir <parent-folder-id> <name>
  drive_raw.py upload <parent-folder-id> <local-file> [remote-name]
  drive_raw.py download <file-id> <dest-path>
  drive_raw.py trash <file-id>

Env: DRIVE_TOKEN_PATH (default /etc/eds-machines/google-drive-fake-token.json),
     DRIVE_CA (default /etc/eds-machines/egress-ca.crt), https_proxy.
Never prints the token. Exits non-zero on API errors.
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

TOKEN_PATH = os.environ.get("DRIVE_TOKEN_PATH", "/etc/eds-machines/google-drive-fake-token.json")
CA_PATH = os.environ.get("DRIVE_CA", "/etc/eds-machines/egress-ca.crt")

with open(TOKEN_PATH) as _fh:
    _tok = json.load(_fh)
_ctx = (ssl.create_default_context(cafile=CA_PATH) if os.path.exists(CA_PATH)
        else ssl.create_default_context())
_opener = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=_ctx),
    urllib.request.ProxyHandler({"https": os.environ.get("https_proxy") or "http://egress-proxy:8080"}))
_BEARER = "Bearer"
_AUTH = _BEARER + " " + _tok["token"]

def _call(method, url, body=None, headers=None):
    h = {"Authorization": _AUTH}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with _opener.open(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        sys.stderr.write(f"HTTP {e.code}: {e.read().decode(errors='replace')[:800]}\n")
        sys.exit(1)

def _get_json(url):
    _st, raw = _call("GET", url)
    return json.loads(raw)

def cmd_list(folder_id):
    token = None
    while True:
        params = {"q": f"trashed=false and '{folder_id}' in parents",
                  "fields": "files(id,name,mimeType,size,modifiedTime),nextPageToken",
                  "pageSize": "200", "supportsAllDrives": "true",
                  "includeItemsFromAllDrives": "true"}
        if token:
            params["pageToken"] = token
        data = _get_json("https://www.googleapis.com/drive/v3/files?" + urllib.parse.urlencode(params))
        for f in data.get("files", []):
            kind = "DIR " if f["mimeType"] == "application/vnd.google-apps.folder" else "FILE"
            print(f"[{kind}] {f['name']}\t{f['id']}\t{f.get('size', '')}")
        token = data.get("nextPageToken")
        if not token:
            break

def cmd_search(query):
    params = {"q": f"trashed=false and {query}",
              "fields": "files(id,name,mimeType,parents)", "pageSize": "100",
              "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
    data = _get_json("https://www.googleapis.com/drive/v3/files?" + urllib.parse.urlencode(params))
    for f in data.get("files", []):
        kind = "DIR " if f["mimeType"] == "application/vnd.google-apps.folder" else "FILE"
        print(f"[{kind}] {f['name']}\t{f['id']}\tparents={f.get('parents')}")

def cmd_mkdir(parent_id, name):
    body = json.dumps({"name": name, "mimeType": "application/vnd.google-apps.folder",
                       "parents": [parent_id]}).encode()
    _st, raw = _call("POST", "https://www.googleapis.com/drive/v3/files?supportsAllDrives=true",
                     body=body, headers={"Content-Type": "application/json"})
    f = json.loads(raw)
    # Guard: a metadata-less create returns an "Untitled" octet-stream — that is NOT a folder.
    if f.get("mimeType") != "application/vnd.google-apps.folder":
        sys.stderr.write(f"ERROR: created item is not a folder: {f}\n")
        sys.exit(1)
    print(f["id"])

def cmd_upload(parent_id, local_path, remote_name=None):
    remote_name = remote_name or os.path.basename(local_path)
    with open(local_path, "rb") as fh:
        content = fh.read()
    boundary = uuid.uuid4().hex
    metadata = {"name": remote_name, "parents": [parent_id]}
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            f"{json.dumps(metadata)}\r\n"
            f"--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n").encode() \
        + content + f"\r\n--{boundary}--".encode()
    _st, raw = _call("POST",
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&supportsAllDrives=true",
        body=body, headers={"Content-Type": f"multipart/related; boundary={boundary}"})
    print(json.loads(raw)["id"])

def cmd_download(file_id, dest):
    _st, raw = _call("GET", f"https://www.googleapis.com/drive/v3/files/{file_id}?alt=media&supportsAllDrives=true")
    with open(dest, "wb") as fh:
        fh.write(raw)
    print(f"wrote {len(raw)} bytes to {dest}")

def cmd_trash(file_id):
    # PATCH, not DELETE: files.delete removes the file permanently, skipping the trash.
    _st, raw = _call("PATCH",
        f"https://www.googleapis.com/drive/v3/files/{file_id}?supportsAllDrives=true&fields=id,trashed",
        body=json.dumps({"trashed": True}).encode(), headers={"Content-Type": "application/json"})
    if json.loads(raw).get("trashed") is not True:
        sys.stderr.write(f"ERROR: {file_id} is not in the trash\n")
        sys.exit(1)
    print(f"trashed {file_id}")

def main():
    args = sys.argv[1:]
    if not args:
        sys.stderr.write(__doc__)
        sys.exit(2)
    cmd, rest = args[0], args[1:]
    if cmd == "list" and rest:
        cmd_list(rest[0])
    elif cmd == "search" and rest:
        cmd_search(rest[0])
    elif cmd == "mkdir" and len(rest) >= 2:
        cmd_mkdir(rest[0], rest[1])
    elif cmd == "upload" and len(rest) >= 2:
        cmd_upload(rest[0], rest[1], rest[2] if len(rest) > 2 else None)
    elif cmd == "download" and len(rest) >= 2:
        cmd_download(rest[0], rest[1])
    elif cmd == "trash" and rest:
        cmd_trash(rest[0])
    else:
        sys.stderr.write(__doc__)
        sys.exit(2)

if __name__ == "__main__":
    main()
