# Raw Drive API access (outside hermes-artifacts/)

Use when the user asks to inspect or write Drive beyond `hermes-artifacts/` —
list the My Drive root, browse an arbitrary folder by id, count entries, or
create folders/files in user work-project folders (e.g. `wk-*` projects under
`edward/Personal/work/`). `drive.py` cannot do this: its paths all start at
`hermes-artifacts/`. Call the Drive v3 REST API directly with the same OAuth token — or use the bundled helper
`scripts/drive_raw.py` (list/search/mkdir/upload/download/trash), which
packages the token/proxy/CA boilerplate. Reads need no confirmation; writes
require explicit user direction, and the raw API has none of `drive.py`'s path
guards — verify the target folder id before writing.

## Recipe

1. Get the token path from `$DRIVE auth-status` (the `token_path` field).
   Do NOT assume the documented default `$HERMES_HOME/google_token.json` —
   deployments may point `DRIVE_TOKEN_PATH` elsewhere.
2. Load the JSON. Fields: `token` (access token), `client_id`,
   `client_secret`, `refresh_token`, `scopes`, `expiry`, `token_uri`.
   Parse `expiry` defensively — it may be an ISO 8601 string rather than
   epoch seconds. Send the access token as
   `Authorization: Bearer *** Never print its value; if the user asks
   what token is used, describe location/format/scope, not the string.
3. Call `GET https://www.googleapis.com/drive/v3/files`:
   - My Drive root: `q='root' in parents and trashed=false`
   - Any folder: `q='<folder-id>' in parents and trashed=false`
   - `fields=files(id,name,mimeType,size,modifiedTime),nextPageToken`,
     `pageSize=200`; follow `nextPageToken` via `&pageToken=***
4. The `hermes-artifacts/` folder id is the `root` key of
   `$HERMES_HOME/drive-zone-map.json`; ignore any other key.

## Network egress (container)

Direct DNS to `googleapis.com` fails here; outbound HTTPS must go through
the egress proxy. Build the request with:

- the proxy from the `https_proxy` env var — it is set in the `terminal`
  tool's shell, but other execution contexts (e.g. `execute_code` kernels)
  may lack it and die at DNS; run the script via `terminal` or pass the
  proxy explicitly,
- a TLS context trusting the egress CA at
  `/etc/eds-machines/egress-ca.crt`.

Python skeleton:

```python
import json, os, ssl, urllib.request
tok = json.load(open(TOKEN_PATH))
ctx = ssl.create_default_context(cafile="/etc/eds-machines/egress-ca.crt")
opener = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=ctx),
    urllib.request.ProxyHandler({"https": os.environ["https_proxy"]}))
req = urllib.request.Request(url,
    headers={"Authorization": "***" + tok["token"]})
with opener.open(req, timeout=30) as r:
    data = json.loads(r.read())
```

## Writing outside hermes-artifacts/

- Folder/file creation: `POST /drive/v3/files` with a JSON metadata body.
  **Always send `Content-Type: application/json` explicitly** — without it
  Drive silently ignores the body and creates an empty "Untitled"
  application/octet-stream file at the root instead of failing. The response
  still carries an id, so it looks like success; check `mimeType` in the
  response (or GET the id back) before using it.
- File content upload: `POST
  https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart`
  (multipart/related: JSON metadata part + content part), with
  `supportsAllDrives=true`. Works through the egress proxy.
- Verify every write before reporting it: list the parent folder, then read
  content back with `GET /files/{id}?alt=media` and compare bytes.
- Trash = `PATCH /files/{id}` with `{"trashed": true}` (recoverable). Never use
  `DELETE /files/{id}`: it deletes permanently, skipping the trash.
- A `403` with body `"The specified parent is not a folder"` (`parentNotAFolder`)
  on upload means the parent id is not a folder — usually the fallout of the
  Content-Type pitfall above. GET the id's `mimeType`/`parents` to diagnose;
  don't retry the upload.
- Known layout (ids can change — verify by name before writing): user
  work-projects live at My Drive `edward/Personal/work/` (edward:
  `0B9pnOaYS9Q7HdHZZQ0VUR2c0eFk`, Personal: `1FXhLl3npNJ5EDYBc5SCS2Q0vF8WI10U-`,
  work: `1ocyqGwOjcSrjkC3HUeKO1_rkibUHim67`). New `wk-*` projects are folders
  created there, alongside the existing ones.

## Pitfalls

- Keep token handling INSIDE the script file. An inline shell one-liner like
  `TOKEN=*** -c "...token file...")` can be rewritten by secret
  redaction before execution, producing a bash syntax error — write a small
  script and run that instead. Redaction can also corrupt a script AT
  INSTALL TIME (observed: a bundled `Bearer` literal mangled into `"***"`
  plus a stray `}` → `SyntaxError` on first run). If a helper dies with a
  syntax error near the auth-header line, fix the literal in place and build
  the header from parts (e.g. `_BEARER = "Bearer"` then concatenate) so the
  redactor has no single secret-shaped token to match.
- Drive allows several same-name files in one folder (e.g. multiple `.gitignore` at the root); they are distinct entries with distinct ids.
  Sort folders before files when presenting, and dedupe by id, not name.
- Through the egress proxy, `PATCH /files/{id}` with `addParents`/`removeParents` can return 200 without applying the change (silent no-op — verify `parents` in the response). To move a file: re-upload it to the new parent (multipart POST works), verify, then DELETE (trash) the old copy.
- If the access token is expired and refresh fails, the OAuth refresh
  endpoint is the part the egress proxy is documented to block (see the
  `google-workspace` skill, Container vs Host Considerations) — stop and
  tell the user rather than retrying in a loop.
- A `403` with an empty `text/plain` body (or `Tunnel connection failed: 403`
  on CONNECT) from a googleapis.com host is the egress proxy refusing that
  path/host — not an auth failure and not Google's error format. Report host,
  method and path and ask for an allowlist addition; do not retry in a loop.
  Paths seen refused: `/drive/v3/drives` (shared-drive listing),
  `drives.googleapis.com`, `/discovery/v1/apis/...`.
- Drive "Workspaces" (left sidebar, from the old Priority page) are UI-only
  collections of file shortcuts — no storage, no permissions, not shareable
  as a unit. The Drive API has no workspaces resource, id, or URL pattern, so
  they never appear in `files.list` or `drives.list` regardless of
  `supportsAllDrives`/`includeItemsFromAllDrives` (confirm against the API
  reference's resource list before trusting this). When the user mentions a
  workspace they created, ask for the underlying file/folder ids and query by
  parent; Shared Drives or a My Drive folder of shortcuts are the
  API-addressable equivalents.
