"""Shared path bootstrap helpers for tests."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
CODE = ROOT / "code"
TOOLS = ROOT / "tools"


def ensure_path(*dirs: Path) -> None:
    """Insert each directory at the front of sys.path if not already present."""
    for d in reversed(dirs):
        s = str(d)
        if s not in sys.path:
            sys.path.insert(0, s)


def add_tools_path() -> Path:
    """Ensure tools/ is on sys.path and return its Path."""
    ensure_path(TOOLS)
    return TOOLS
