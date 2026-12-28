---
name: drive
description: "Google Drive artifact store: upload, download, list, mkdir, delete, copy, move and search every non-source file you generate, in hermes-artifacts/<project>/."
version: 0.3.0
author: esumerfd
license: MIT
platforms: [linux, macos]
required_credential_files:
  - path: google_token.json
    description: Google OAuth2 token with the drive scope (created by the google-workspace skill setup)
metadata:
  hermes:
    tags: [Google, Drive, Storage, Artifacts, Files]
    related_skills: [google-workspace]
---

# Drive: Google Drive Artifact Store

## What goes where

- **Source files go to Git.** Large source files go in the same repository
  through Git LFS.
- **All other files go to Drive**, whatever their size or format, in
  `hermes-artifacts/<project>/<files>` (under `My Drive/edward/`).
- No subdirectories are specified at this layer. A project may define its own.

Local files are staging: upload before reporting the work done. Never write
through the local Drive for Desktop mount. Nothing is cleaned up automatically.

```bash
# hermes-skill-cli installs this skill at a deterministic location. Never edit
# the installed copy: change it in the hermes-marketplace repo and reinstall.
DRIVE_SKILL="${HERMES_HOME:-$HOME/.hermes}/skills/marketplace/drive-skill"
DRIVE="python $DRIVE_SKILL/scripts/drive.py"
```

Every command prints JSON on stdout. Exit codes: 0 ok, 1 error, 2 not found or
bad arguments, 13 permission denied, 17 already exists, 64 bad value.

If `$DRIVE auth-status` does not report `"authenticated": true`, report that to
the user. Do not run an OAuth flow, and do not create or refresh token files.

## Commands

Paths start at the project. Run `$DRIVE list` first and reuse a matching
project; a new project folder is created by the first upload.

```bash
$DRIVE list                                   # the projects
$DRIVE list wk-graphify --recursive           # each entry has a relative "path"

# Upload: the second argument is the destination FOLDER. A same-name file is
# replaced (Drive keeps the old revision).
$DRIVE upload ./report.md wk-graphify
$DRIVE upload ./out.csv wk-graphify --filename results.csv
$DRIVE upload ./scratch.bin wk-graphify --non-critical   # skipped when quota < 10%

$DRIVE download wk-graphify/report.md --dest .           # or a folder, recursively
$DRIVE mkdir wk-graphify/run-7

# Copy or move into a destination folder; refuses to overwrite
$DRIVE copy wk-graphify/model.pt wk-models
$DRIVE move wk-graphify/draft.csv wk-models

# Delete: moves to the Drive trash; a non-empty folder needs --recursive
$DRIVE delete wk-graphify/run-7 --recursive

# Search all of Drive by name or content
$DRIVE search "quarterly report" --max 10 --mime application/pdf

$DRIVE quota                                  # check before large writes
eval "$($DRIVE quota --env)"                  # sets DRIVE_QUOTA_REMAINING
```

Every write is read back (name, parent, size) and fails with exit code 1 if it
did not land. Files at the root, `..`, and deleting or moving a whole project
are refused with exit code 13.

Uploads under 10 MB go in one request. Larger files use resumable uploads in
8 MB chunks (32 MB above 500 MB). Requests are limited to 20 per second and
retried with exponential backoff on rate-limit and server errors.

## Outside hermes-artifacts/

Other folders, such as the `wk-*` projects under `edward/Personal/work/`, are
out of reach of `drive.py`. Use `scripts/drive_raw.py`
(list/search/mkdir/upload/download/trash) and read
`references/raw-api-access.md` first. Writing there needs explicit user
direction, and has none of `drive.py`'s guards.

## MCP server (coordinator proxy)

`scripts/drive_mcp.py` serves the same commands as MCP tools (`drive_upload`,
`drive_list`, ...). Remote nodes reach Drive through the coordinator instead of
holding OAuth credentials.

```yaml
# ~/.hermes/config.yaml
mcp_servers:
  drive:
    command: python
    # /opt/data = $HERMES_HOME inside the container
    args: ["/opt/data/skills/marketplace/drive-skill/scripts/drive_mcp.py"]
```

## Environment

| Variable | Default |
|----------|---------|
| `DRIVE_TOKEN_PATH` | `$HERMES_HOME/google_token.json` |
| `DRIVE_ZONE_MAP` | `$HERMES_HOME/drive-zone-map.json` (historical name; only its `root` key, the `hermes-artifacts/` folder ID, is used) |
