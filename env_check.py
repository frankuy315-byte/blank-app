"""Environment guard for Reddit Story Forge (Windows .venv-only workflow)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Supported CPython range for faster-whisper / torch wheels on Windows.
MIN_PYTHON = (3, 10)
MAX_PYTHON = (3, 12)

PROJECT_ROOT = Path(__file__).resolve().parent
VENV_DIR = PROJECT_ROOT / ".venv"


def _in_project_venv() -> bool:
    """Return True when the active interpreter lives in this project's .venv."""
    exe = Path(sys.executable).resolve()
    try:
        exe.relative_to(VENV_DIR.resolve())
        return True
    except ValueError:
        return False


def _python_version_ok() -> bool:
    v = sys.version_info[:2]
    return MIN_PYTHON <= v <= MAX_PYTHON


def enforce() -> None:
    """Exit with a clear message if Python version or venv requirements fail."""
    errors: list[str] = []

    if not _python_version_ok():
        lo = ".".join(map(str, MIN_PYTHON))
        hi = ".".join(map(str, MAX_PYTHON))
        errors.append(
            f"Python {sys.version_info.major}.{sys.version_info.minor} is not supported. "
            f"Use CPython {lo}–{hi} inside the project .venv."
        )

    if not VENV_DIR.is_dir():
        errors.append(
            f"Missing virtual environment at {VENV_DIR}.\n"
            "Create it with:  py -3.11 -m venv .venv"
        )
    elif not _in_project_venv():
        errors.append(
            "Run this app from the project .venv only.\n"
            f"Activate:  .\\.venv\\Scripts\\Activate.ps1\n"
            f"Current interpreter: {sys.executable}"
        )

    if errors:
        banner = "\n\n".join(f"  • {e}" for e in errors)
        print(
            "Reddit Story Forge — environment check failed\n"
            f"{banner}\n\n"
            "Quick start (PowerShell):\n"
            "  py -3.11 -m venv .venv\n"
            "  .\\.venv\\Scripts\\Activate.ps1\n"
            "  pip install -r requirements.txt\n"
            "  .\\run.ps1",
            file=sys.stderr,
        )
        raise SystemExit(1)


if __name__ == "__main__":
    enforce()
    print("Environment OK:", sys.executable)
