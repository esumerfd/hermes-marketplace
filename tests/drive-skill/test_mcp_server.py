"""MCP server exposing Drive operations to the coordinator."""

import asyncio
import json
from unittest.mock import MagicMock

import pytest

pytest.importorskip("mcp")

from drive_skill.mcp_server import build_server

TOOLS = {"drive_upload", "drive_download", "drive_list", "drive_mkdir", "drive_delete",
         "drive_copy", "drive_move", "drive_search", "drive_quota"}


@pytest.fixture
def client():
    return MagicMock()


def test_tools_take_paths_not_zones(client):
    tools = asyncio.run(build_server(client).list_tools())
    assert {t.name for t in tools} == TOOLS
    assert "zone" not in json.dumps([t.model_dump(mode="json") for t in tools])


def test_upload_delegates(client):
    client.upload.return_value = {"id": "f1"}
    result = asyncio.run(build_server(client).call_tool("drive_upload", {"local_path": "/tmp/a", "path": "wk-a"}))
    client.upload.assert_called_once_with(local_path="/tmp/a", path="wk-a", filename=None, non_critical=False)
    assert json.loads(result.content[0].text) == {"id": "f1"}


def test_domain_errors_reach_the_caller_with_their_message(client):
    from mcp.server.mcpserver.exceptions import ToolError
    client.delete.side_effect = PermissionError("needs <project>/...")
    with pytest.raises(ToolError, match="PermissionError: needs"):
        asyncio.run(build_server(client).call_tool("drive_delete", {"path": "wk-a"}))
