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
    _print(c.upload(local_path=a.local_path, path=a.path, filename=a.filename, non_critical=a.non_critical))


def cmd_download(a, c):
    _print({"downloaded": str(c.download(path=a.path, dest=a.dest))})


def cmd_list(a, c):
    _print(c.list(path=a.path, recursive=a.recursive))


def cmd_mkdir(a, c):
    _print(c.mkdir(path=a.path))


def cmd_delete(a, c):
    _print(c.delete(path=a.path, recursive=a.recursive))


def cmd_copy(a, c):
    _print(c.copy(src_path=a.src, dest_path=a.dest))


def cmd_move(a, c):
    _print(c.move(src_path=a.src, dest_path=a.dest))


def cmd_search(a, c):
    mimes = a.mime.split(",") if a.mime else None
    _print(c.search(query=a.query, max_results=a.max, mime_types=mimes))


def cmd_quota(a, c):
    q = c.quota()
    if a.env:
        print(f"export DRIVE_QUOTA_REMAINING={q['remaining_pct']}")
    else:
        _print({**q, "DRIVE_QUOTA_REMAINING": q["remaining_pct"]})


def cmd_auth_status(a, c):
    status = c.auth.status()
    _print(status)
    return 0 if status["authenticated"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="drive", description="Google Drive artifact store: hermes-artifacts/<project>/<files>")
    p.add_argument("--quiet", "-q", action="store_true", help="Only log errors")
    p.add_argument("--root-map", help="JSON file with the hermes-artifacts folder ID under 'root' "
                                      "(default $HERMES_HOME/drive-zone-map.json)")
    p.add_argument("--token", help="Path to the OAuth token (default $HERMES_HOME/google_token.json)")
    sub = p.add_subparsers(dest="command")

    def add(name, func, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(func=func)
        return sp

    s = add("upload", cmd_upload, "Upload a local file into a project folder")
    s.add_argument("local_path")
    s.add_argument("path", help="Destination folder, <project>[/...]; created if missing")
    s.add_argument("--filename", "-n", help="Name on Drive (default: local basename)")
    s.add_argument("--non-critical", action="store_true", help="Skip if Drive quota is below 10%%")

    s = add("download", cmd_download, "Download a file or folder")
    s.add_argument("path")
    s.add_argument("--dest", "-d", default=".")

    s = add("list", cmd_list, "List a path; without one, list the projects")
    s.add_argument("path", nargs="?", default="")
    s.add_argument("--recursive", "-r", action="store_true")

    s = add("mkdir", cmd_mkdir, "Create a folder (and parents)")
    s.add_argument("path")

    s = add("delete", cmd_delete, "Move a file or folder inside a project to the Drive trash")
    s.add_argument("path")
    s.add_argument("--recursive", "-r", action="store_true", help="Allow deleting a non-empty folder")

    for name, func in (("copy", cmd_copy), ("move", cmd_move)):
        s = add(name, func, f"{name.capitalize()} a file or folder into a destination folder")
        s.add_argument("src")
        s.add_argument("dest")

    s = add("search", cmd_search, "Search Drive by name or content")
    s.add_argument("query")
    s.add_argument("--max", "-m", type=int, default=10)
    s.add_argument("--mime", "-M", help="Comma-separated MIME types")

    s = add("quota", cmd_quota, "Show storage quota and DRIVE_QUOTA_REMAINING")
    s.add_argument("--env", action="store_true", help="Print as a shell export line")

    add("auth-status", cmd_auth_status, "Check the OAuth token")
    return p


def _default_client(args):
    from drive_skill.drive import DriveClient
    return DriveClient(token_path=args.token, root_map_path=args.root_map)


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
