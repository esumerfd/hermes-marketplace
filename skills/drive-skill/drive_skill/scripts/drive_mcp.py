#!/usr/bin/env python3
"""MCP stdio server launcher for the installed Hermes skill."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drive_skill.mcp_server import main

main()
