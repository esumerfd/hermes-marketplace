"""MCP (stdio) server exposing Drive artifact operations (design §7.2, Phase 4).

Runs on eds-studio, where the Drive credential lives. The coordinator
registers it as an MCP server; remote nodes reach Drive through the
coordinator instead of holding OAuth credentials themselves.

Only agent operations are exposed. bootstrap / init-project / init-zone stay
CLI-only for the orchestrator.

    python -m drive_skill.mcp_server
"""

import functools

from googleapiclient.errors import HttpError
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from drive_skill.drive import DriveClient

DOMAIN_ERRORS = (OSError, ValueError, HttpError)  # OSError covers Permission/FileNotFound/FileExists


def _tool(server: MCPServer):
    """Register a tool whose domain errors reach the caller as ToolError messages."""
    def register(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except DOMAIN_ERRORS as e:
                raise ToolError(f"{type(e).__name__}: {e}") from e
        server.add_tool(wrapper)
        return fn
    return register


def build_server(client: DriveClient | None = None) -> MCPServer:
    c = client or DriveClient()
    server = MCPServer("drive")

    @_tool(server)
    def drive_upload(local_path: str, zone: str, path: str = "", filename: str | None = None,
                     non_critical: bool = False) -> dict:
        """Upload a local file into a zone folder (created if missing)."""
        return c.upload(local_path=local_path, zone=zone, path=path, filename=filename,
                        non_critical=non_critical)

    @_tool(server)
    def drive_download(drive_path: str, zone: str, dest: str = ".") -> dict:
        """Download a file or folder from a zone into a local directory."""
        return {"downloaded": str(c.download(drive_path=drive_path, zone=zone, dest=dest))}

    @_tool(server)
    def drive_list(path: str, zone: str, recursive: bool = False) -> list[dict]:
        """List a zone path."""
        return c.list(path=path, zone=zone, recursive=recursive)

    @_tool(server)
    def drive_mkdir(path: str, zone: str) -> dict:
        """Create a folder (and parents) in a zone."""
        return c.mkdir(path=path, zone=zone)

    @_tool(server)
    def drive_delete(path: str, zone: str, recursive: bool = False) -> dict:
        """Move a file or folder to the Drive trash."""
        return c.delete(path=path, zone=zone, recursive=recursive)

    @_tool(server)
    def drive_copy(src_path: str, dest_path: str, from_zone: str, to_zone: str) -> dict:
        """Copy a file or folder into a destination folder, possibly across zones."""
        return c.copy(src_path=src_path, dest_path=dest_path, from_zone=from_zone, to_zone=to_zone)

    @_tool(server)
    def drive_move(src_path: str, dest_path: str, from_zone: str, to_zone: str) -> dict:
        """Move a file or folder into a destination folder, possibly across zones."""
        return c.move(src_path=src_path, dest_path=dest_path, from_zone=from_zone, to_zone=to_zone)

    @_tool(server)
    def drive_search(query: str, max_results: int = 10, mime_types: list[str] | None = None) -> list[dict]:
        """Search Drive by file name or content."""
        return c.search(query=query, max_results=max_results, mime_types=mime_types)

    @_tool(server)
    def drive_quota() -> dict:
        """Storage quota; skip non-critical writes when remaining_pct < 10."""
        return c.quota()

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
