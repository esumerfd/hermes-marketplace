"""Install the drive skill into a Hermes skills directory.

    python -m drive_skill.install            # -> $HERMES_HOME/skills/productivity/drive

Hermes runs in Docker with only ~/.hermes mounted, so the skill is copied
there rather than symlinked.
"""

import os
import shutil
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
CATEGORY = "productivity"
NAME = "drive"
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", "tests", "scripts", "SKILL.md", ".pytest_cache")


def default_skills_dir() -> Path:
    home = os.environ.get("HERMES_HOME", "").strip()
    return (Path(home) if home else Path.home() / ".hermes") / "skills"


def install(skills_dir: Path | None = None) -> Path:
    dest = Path(skills_dir or default_skills_dir()) / CATEGORY / NAME
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copy2(PACKAGE_DIR / "SKILL.md", dest / "SKILL.md")
    shutil.copytree(PACKAGE_DIR / "scripts", dest / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(PACKAGE_DIR, dest / "drive_skill", ignore=SKIP)
    return dest


if __name__ == "__main__":
    target = install(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print(f"Installed drive skill to {target}")
