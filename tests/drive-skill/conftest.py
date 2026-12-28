"""Make the published skill tree importable; tests stay outside it so they are not hashed or installed."""

import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[2] / "skills" / "drive-skill"
sys.path.insert(0, str(SKILL))
sys.dont_write_bytecode = True
