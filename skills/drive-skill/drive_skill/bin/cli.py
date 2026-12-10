#!/usr/bin/env python3
"""$DRIVE — Google Drive artifact store CLI for Hermes agents.

All results are JSON on stdout; logs and errors go to stderr.
Exit codes: 0 ok, 1 error, 2 not found, 13 permission denied, 17 exists, 64 bad usage.
"""

import argparse
import json
import logging
import sys

from googleapiclient.errors import HttpError

from drive_skill.zones import ZONE_PERMISSIONS

logger = logging.getLogger("drive")

EXIT_CODES = [
    (PermissionError, 13),
    (FileNotFoundError, 2),
    (FileExistsError, 17),
    (ValueError, 64),
    (OSError, 1),
    (HttpError, 1),
]


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def cmd_upload(a, c):
    _print(c.upload(local_path=a.local_path, zone=a.zone, path=a.path, filename=a.filename,
                    non_critical=a.non_critical))


def cmd_download(a, c):
    _print({"downloaded": str(c.download(drive_path=a.drive_path, zone=a.zone, dest=a.dest,
                                         filename=a.filename))})


def cmd_list(a, c):
    _print(c.list(path=a.path, zone=a.zone, recursive=a.recursive))


def cmd_mkdir(a, c):
    _print(c.mkdir(path=a.path, zone=a.zone))


def cmd_delete(a, c):
    _print(c.delete(path=a.path, zone=a.zone, recursive=a.recursive))


def cmd_copy(a, c):
    _print(c.copy(src_path=a.src, dest_path=a.dest, from_zone=a.from_zone, to_zone=a.to_zone))


def cmd_move(a, c):
    _print(c.move(src_path=a.src, dest_path=a.dest, from_zone=a.from_zone, to_zone=a.to_zone))


def cmd_search(a, c):
    mimes = a.mime.split(",") if a.mime else None
    _print(c.search(query=a.query, max_results=a.max, mime_types=mimes))


def cmd_quota(a, c):
    q = c.quota()
    if a.env:
        print(f"export DRIVE_QUOTA_REMAINING={q['remaining_pct']}")
    else:
        _print({**q, "DRIVE_QUOTA_REMAINING": q["remaining_pct"]})


def cmd_prune(a, c):
    _print(c.prune(zone=a.zone, older_than_days=a.older_than, dry_run=a.dry_run))


def cmd_bootstrap(a, c):
    _print(c.bootstrap(parent=a.parent, rules_path=a.rules))


def cmd_init_project(a, c):
    _print(c.init_project(a.project))


def cmd_init_zone(a, c):
    c.zones.set_folder_id(a.zone, a.folder_id)
    _print({a.zone: a.folder_id})


def cmd_list_zones(a, c):
    mapped = c.zones.list_zones()
    out = {z: {"folder_id": mapped.get(z), "permission": p} for z, p in ZONE_PERMISSIONS.items()}
    for key in ("root", "configs"):
        out[key] = {"folder_id": mapped.get(key), "permission": "admin"}
    _print(out)


def cmd_auth_status(a, c):
    status = c.auth.status()
    _print(status)
    return 0 if status["authenticated"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="drive", description="Google Drive artifact store for Hermes agents")
    p.add_argument("--quiet", "-q", action="store_true", help="Only log errors")
    p.add_argument("--zone-map", "-Z", help="Path to the zone map JSON (default $HERMES_HOME/drive-zone-map.json)")
    p.add_argument("--token", help="Path to the OAuth token (default $HERMES_HOME/google_token.json)")
    sub = p.add_subparsers(dest="command")
    zones = list(ZONE_PERMISSIONS)

    def add(name, func, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(func=func)
        return sp

    s = add("upload", cmd_upload, "Upload a local file into a zone path")
    s.add_argument("local_path")
    s.add_argument("--zone", "-z", required=True, choices=zones)
    s.add_argument("--path", "-p", default="", help="Folder within the zone, created if missing")
    s.add_argument("--filename", "-n", help="Name on Drive (default: local basename)")
    s.add_argument("--non-critical", action="store_true", help="Skip if Drive quota is below 10%%")

    s = add("download", cmd_download, "Download a file or folder")
    s.add_argument("drive_path")
    s.add_argument("--zone", "-z", required=True, choices=zones)
    s.add_argument("--dest", "-d", default=".")
    s.add_argument("--filename", "-n", help="File inside drive_path to download")

    s = add("list", cmd_list, "List a zone path")
    s.add_argument("path", nargs="?", default="")
    s.add_argument("--zone", "-z", required=True, choices=zones)
    s.add_argument("--recursive", "-r", action="store_true")

    s = add("mkdir", cmd_mkdir, "Create a folder (and parents)")
    s.add_argument("path")
    s.add_argument("--zone", "-z", required=True, choices=zones)

    s = add("delete", cmd_delete, "Move a file or folder to the Drive trash")
    s.add_argument("path")
    s.add_argument("--zone", "-z", required=True, choices=zones)
    s.add_argument("--recursive", "-r", action="store_true", help="Allow deleting a non-empty folder")

    for name, func in (("copy", cmd_copy), ("move", cmd_move)):
        s = add(name, func, f"{name.capitalize()} a file or folder into a destination folder")
        s.add_argument("src")
        s.add_argument("dest")
        s.add_argument("--from-zone", "-F", required=True, choices=zones)
        s.add_argument("--to-zone", "-T", required=True, choices=zones)

    s = add("search", cmd_search, "Search Drive by name or content")
    s.add_argument("query")
    s.add_argument("--max", "-m", type=int, default=10)
    s.add_argument("--mime", "-M", help="Comma-separated MIME types")

    s = add("quota", cmd_quota, "Show storage quota and DRIVE_QUOTA_REMAINING")
    s.add_argument("--env", action="store_true", help="Print as a shell export line")

    s = add("prune", cmd_prune, "Trash old files in experiments/ or temp/")
    s.add_argument("--zone", "-z", required=True, choices=["experiments", "temp"])
    s.add_argument("--older-than", type=int, default=30, help="Age in days (default 30)")
    s.add_argument("--dry-run", action="store_true")

    s = add("bootstrap", cmd_bootstrap, "Create hermes-artifacts/ and the zone map (orchestrator)")
    s.add_argument("--parent", default="edward", help="Folder under My Drive (default: edward)")
    s.add_argument("--rules", help="Path to .RULES.md (default: bundled copy)")

    s = add("init-project", cmd_init_project, "Create a project's folder template (orchestrator)")
    s.add_argument("project")

    s = add("init-zone", cmd_init_zone, "Map a zone to a Drive folder ID by hand")
    s.add_argument("zone", choices=zones + ["root", "configs"])
    s.add_argument("folder_id")

    add("list-zones", cmd_list_zones, "Show zone mappings and permissions")
    add("auth-status", cmd_auth_status, "Check the OAuth token")
    return p


def _default_client(args):
    from drive_skill.drive import DriveClient
    return DriveClient(token_path=args.token, zone_map_path=args.zone_map)


def main(argv=None, client_factory=_default_client) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help(sys.stderr)
        return 1
    logging.basicConfig(level=logging.ERROR if args.quiet else logging.INFO,
                        format="%(levelname)s: %(message)s", stream=sys.stderr)
    try:
        return args.func(args, client_factory(args)) or 0
    except tuple(e for e, _ in EXIT_CODES) as e:
        code = next(c for t, c in EXIT_CODES if isinstance(e, t))
        print(json.dumps({"error": type(e).__name__, "message": str(e)}), file=sys.stderr)
        return code


if __name__ == "__main__":
    sys.exit(main())
