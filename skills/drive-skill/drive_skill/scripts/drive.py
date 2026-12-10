#!/usr/bin/env python3
"""$DRIVE launcher for the installed Hermes skill (no pip install needed)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drive_skill.bin.cli import main

sys.exit(main())
