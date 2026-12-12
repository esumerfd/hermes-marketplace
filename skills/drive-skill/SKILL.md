---
name: drive
description: "Google Drive artifact store: upload, download, list, mkdir, delete, copy, move and search heavy artifacts (models, datasets, renders) in zone-scoped hermes-artifacts/ folders."
version: 0.2.2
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

Pushes and pulls large or binary artifacts (model weights, datasets, renders,
PDFs, experiment outputs) to `My Drive/edward/hermes-artifacts/`.
Source code, plans, configs and anything human-readable under ~1 MB belong in
Git, not here.

**Before writing anything, read `drive_skill/.RULES.md` in this skill.** The
same file is at the root of `hermes-artifacts/` on Drive.

```bash
# hermes-skill-cli installs this skill at a deterministic location:
#   $HERMES_HOME/skills/marketplace/drive-skill   (see AGENTS.md at the
#   marketplace root; never edit the installed copy in place).
# FRAGILE: the marketplace/drive-skill subpath is hardcoded. If the installer's
# category or the skill name changes, or the skill is installed elsewhere,
# update DRIVE_SKILL below — nothing else in this file names a location.
DRIVE_SKILL="${HERMES_HOME:-$HOME/.hermes}/skills/marketplace/drive-skill"
DRIVE="python $DRIVE_SKILL/scripts/drive.py"
```

Every command prints JSON on stdout. Exit codes: 0 ok, 1 error, 2 not found,
13 permission denied, 17 already exists, 64 bad usage.

## Setup check

```bash
$DRIVE auth-status    # must report "authenticated": true
$DRIVE list-zones     # every zone needs a folder_id
```

- **Not authenticated:** load the `google-workspace` skill and complete its
  OAuth setup with the `drive` service. This skill reuses the token reported
  by `auth-status` (`token_path` field — not always the documented default
  `$HERMES_HOME/google_token.json`); it has no login of its own.
- **Zones unmapped:** ask the user (the orchestrator) to run `$DRIVE bootstrap`.
  Agents must not run `bootstrap`, `init-zone` or `init-project` themselves.

## Zones

Every command except `search` and `quota` needs `--zone`. The zone decides
what the path is relative to and what is allowed.

| Zone | Access | Path form |
|------|--------|-----------|
| `exports` | read, write, delete | `<project>/{exports,models,renders}/...` |
| `experiments` | read, write, delete (pruned after 30 days) | `<project>/experiments/...` |
| `inputs` | write only: no list, read, delete or overwrite | `<project>/inputs/...` |
| `shared` | read only | `models/...`, `datasets/...`, `templates/...` (a leading `shared/` is fine) |
| `temp` | read, write, delete (auto-cleaned) | anything (a leading `temp/` is fine) |

`configs/` is not reachable by agents. Paths that leave their zone (for example
`--zone exports` with `wk-a/inputs/...`, or `..`) fail with exit code 13.

## Browsing Drive outside the zones

`drive.py` is zone-scoped — it cannot list the My Drive root or folders outside
`hermes-artifacts/`. For read-only inspection of anything else (listing the
root, browsing a folder by id, counting entries), call the Drive v3 API
directly: see `references/raw-api-access.md` for the working recipe (token
path discovery via `auth-status`, egress proxy + CA, pagination, pitfalls).
Any write still goes through `drive.py` with user confirmation.

## Commands

```bash
# Upload: folders on the path are created; a same-name file is replaced (Drive keeps the old revision)
$DRIVE upload ./collected_data.csv --zone exports --path wk-mac-studio/exports/
$DRIVE upload ./frame-0420.png --zone exports --path wk-arch-visual/renders/2026-11/
$DRIVE upload ./scratch.bin --zone temp --non-critical   # skipped when quota < 10%

# Download a file, or a folder recursively
$DRIVE download shared/models/llama-3-8b/ --zone shared --dest /tmp/model/
$DRIVE download wk-a/exports/report.pdf --zone exports --dest .

# List (add --recursive for the whole tree; each entry has a relative "path")
$DRIVE list wk-graphify/experiments/ --zone experiments --recursive

# Create folders
$DRIVE mkdir wk-b/experiments/run-7 --zone experiments

# Delete: moves to the Drive trash; a non-empty folder needs --recursive
$DRIVE delete wk-graphify/experiments/run-2026-10/model.pt --zone experiments

# Copy or move into a destination folder, across zones
$DRIVE copy wk-a/experiments/run-3/model.pt wk-b/models/ --from-zone experiments --to-zone exports
$DRIVE move draft.csv wk-a/exports/ --from-zone temp --to-zone exports

# Search all of Drive by name or content
$DRIVE search "quarterly report" --max 10 --mime application/pdf

# Quota: check before large writes; skip non-critical writes when low is true
$DRIVE quota
eval "$($DRIVE quota --env)"   # sets DRIVE_QUOTA_REMAINING
```

Uploads under 10 MB go in one request. Larger files use resumable uploads in
8 MB chunks (32 MB above 500 MB). Requests are limited to 20 per second per
zone and retried with exponential backoff on rate-limit and server errors.

## Orchestrator commands (human or coordinator only)

```bash
$DRIVE bootstrap --parent edward        # create hermes-artifacts/ tree, upload .RULES.md, write the zone map
$DRIVE init-project wk-graphify         # create {models,renders,exports,inputs,experiments}/ + ARTIFACTS.md
$DRIVE prune --zone experiments --older-than 30 --dry-run
$DRIVE prune --zone temp --older-than 7
$DRIVE init-zone shared <folder-id>     # manual override
```

The zone map lives at `$HERMES_HOME/drive-zone-map.json` (override with
`DRIVE_ZONE_MAP` or `-Z`). `bootstrap` also uploads a copy to
`hermes-artifacts/configs/zone-map.json`.

## MCP server (coordinator proxy)

`scripts/drive_mcp.py` serves the agent commands as MCP tools (`drive_upload`,
`drive_download`, `drive_list`, `drive_mkdir`, `drive_delete`, `drive_copy`,
`drive_move`, `drive_search`, `drive_quota`). Remote nodes reach Drive through
the coordinator instead of holding OAuth credentials.

```yaml
# ~/.hermes/config.yaml
mcp_servers:
  drive:
    command: python
    # Path is the install location inside the container (/opt/data = $HERMES_HOME);
    # see the DRIVE_SKILL note above for the matching host-side path.
    args: ["/opt/data/skills/marketplace/drive-skill/scripts/drive_mcp.py"]
```

## Recording artifacts in Git

Record where a Drive artifact lives in Git (for example in `MEMORY.md`) so
the repository stays light:
`Model trained 2026-11-29: hermes-artifacts/wk-models/models/finetuned-v1.pt`.

## Environment

| Variable | Default |
|----------|---------|
| `DRIVE_TOKEN_PATH` | `$HERMES_HOME/google_token.json` |
| `DRIVE_ZONE_MAP` | `$HERMES_HOME/drive-zone-map.json` |
