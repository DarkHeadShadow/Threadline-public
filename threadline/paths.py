"""Where Threadline's own files and the user's files are, run from source or as a packaged (PyInstaller) app.

From source: the resources are in the repository (ui/dist, assets), the default case is ugy.threadline next to it.
Packaged: the resources are inside the bundle (sys._MEIPASS), the program folder may be read-only, so the default case
goes to the user's Documents/Threadline folder. The user's own settings and the recent-cases list are kept per system:
Windows %LOCALAPPDATA%\\Threadline, macOS ~/Library/Application Support/Threadline, Linux $XDG_DATA_HOME (or
~/.local/share)/Threadline. None of these is ever inside a case.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
SOURCE_ROOT = Path(__file__).resolve().parent.parent


def resource_root() -> Path:
    """The folder holding ui/dist and assets: the bundle when packaged, the repository otherwise."""
    return Path(getattr(sys, "_MEIPASS", SOURCE_ROOT)) if FROZEN else SOURCE_ROOT


def ui_dir() -> Path:
    return resource_root() / "ui" / "dist"


def window_icon() -> Path | None:
    """The window / taskbar icon. On macOS the .app bundle's own icon is used, so none is passed."""
    brand = resource_root() / "assets" / "brand"
    if sys.platform == "darwin":
        return None
    icon = brand / "threadline.ico" if os.name == "nt" else brand / "png" / "icon-256.png"
    return icon if icon.exists() else None


def data_dir(platform: str | None = None, environ: dict | None = None, home: Path | None = None) -> Path:
    """Per-user folder for the program's own settings; created when used. Arguments are for tests."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    home = home or Path.home()
    if platform.startswith("win"):
        base = Path(environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / "Threadline"


def ensure_data_dir() -> Path:
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def default_case() -> Path:
    """The case opened when none is given and none was opened before."""
    if FROZEN:
        return Path.home() / "Documents" / "Threadline" / "ugy.threadline"
    return SOURCE_ROOT / "ugy.threadline"


def relaunch_command(case: Path, options: list[str]) -> list[str]:
    """How to start another Threadline process on a case (switching cases from the UI)."""
    if FROZEN:
        return [sys.executable, str(case), *options]
    return [sys.executable, "-m", "threadline.app", str(case), *options]


def working_dir() -> Path:
    """Where a relaunched process starts: the bundle's folder when packaged, the repository otherwise."""
    return Path(sys.executable).parent if FROZEN else SOURCE_ROOT
