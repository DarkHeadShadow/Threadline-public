"""Entry point: python -m threadline.app [<case folder>] [--create] [--no-browser] [--window]

Without a case folder the most recently opened case is opened (else ugy.threadline next to the program).

By default the UI opens in the system browser. With --window it opens in its own desktop window (pywebview, on Windows
WebView2) with the Threadline icon, and closing the window stops the server and closes the case.
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from .api.app import create_app, new_token
from . import paths
from .cases import CaseDirectory
from .core.case import open_case

APP_ID = "Threadline.Forensic.Timeline"   # Windows taskbar identity: groups the window under the Threadline icon


def _data_dir() -> Path:
    """Per-user folder for the window's own settings (theme, panel sizes); never inside a case, never evidence."""
    return paths.ensure_data_dir()


def _quiet_console() -> None:
    """Started with pythonw (no console), stdout/stderr are None: send them to a log file instead of losing errors."""
    if sys.stdout is None or sys.stderr is None:
        log = open(_data_dir() / "threadline.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives as long as the process
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log


def bind_port(store: Path, wait: float = 4.0) -> socket.socket:
    """A loopback socket on the port used last time, if it can be had within `wait` seconds (a case switch: the closing
    window still holds it for a moment), else on a free one, which is then remembered. The page's origin includes the
    port, and the window keeps its tabs, drafts and settings per origin: a new port every start would lose them."""
    try:
        last = int(store.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        last = 0
    deadline = time.monotonic() + (wait if 1024 < last < 65536 else 0)
    while True:
        sock = socket.socket()
        try:
            sock.bind(("127.0.0.1", last if 1024 < last < 65536 else 0))
            break
        except OSError:
            sock.close()
            if time.monotonic() >= deadline:
                sock = socket.socket()
                sock.bind(("127.0.0.1", 0))
                break
            time.sleep(0.2)
    try:
        store.write_text(str(sock.getsockname()[1]), encoding="ascii")
    except OSError:
        pass
    return sock


class WindowPicker:
    """The system's file/folder picker of the desktop window, for choosing evidence (POST /api/v1/pick)."""

    def __init__(self) -> None:
        self.window = None
        self._lock = threading.Lock()

    def __call__(self, mode: str) -> list[str]:
        import webview
        if self.window is None:
            return []
        with self._lock:                      # one dialog at a time
            kind = webview.FileDialog.FOLDER if mode == "folder" else webview.FileDialog.OPEN
            chosen = self.window.create_file_dialog(kind, allow_multiple=mode != "folder")
        return [str(p) for p in (chosen or [])]


def run_window(url: str, title: str, server: uvicorn.Server, sock: socket.socket, picker: WindowPicker | None = None) -> None:
    try:
        import webview
    except ImportError:
        sys.exit("Az asztali ablakhoz a pywebview csomag kell: pip install -r requirements.txt")

    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(200):                      # the window must not open before the server answers
        if server.started:
            break
        time.sleep(0.05)
    if os.name == "nt":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    # Downloads (reports, attachments) ask where to save with the system dialog; without this WebView2 drops them.
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True   # a link inside a message never navigates the app away
    window = webview.create_window(title, url, width=1440, height=900, min_size=(960, 620), background_color="#141518", text_select=True)
    if picker is not None:
        picker.window = window
    icon = paths.window_icon()
    try:
        webview.start(gui="edgechromium" if os.name == "nt" else None, icon=str(icon) if icon else None,
                      private_mode=False, storage_path=str(_data_dir() / "webview"))
    finally:
        server.should_exit = True             # closing the window stops the server
        thread.join(timeout=10)


def main(argv: list[str] | None = None) -> None:
    _quiet_console()
    parser = argparse.ArgumentParser(prog="threadline")
    parser.add_argument("case", type=Path, nargs="?", help="case folder, e.g. ugy.threadline (default: the last one opened)")
    parser.add_argument("--create", action="store_true", help="create the case folder if it does not exist")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--window", action="store_true", help="open in its own desktop window instead of the browser (needs pywebview)")
    args = parser.parse_args(argv)
    if paths.FROZEN and not args.no_browser:
        args.window = True                   # the packaged app always opens in its own window

    directory = CaseDirectory(_data_dir() / "recent.json", Path.cwd())
    if args.case is None:
        args.case = directory.last() or paths.default_case()
        if paths.FROZEN and not (Path(args.case) / "threadline.db").exists():
            args.create = True               # first start of the installed app: an empty case in Documents/Threadline
    case = open_case(args.case, create=args.create)
    try:   # sources recorded with relative paths: made absolute once, against the folder they are read from now (logged)
        from .core.sources import absolutize_paths
        absolutize_paths(case.db, case.audit, Path.cwd())
    except Exception:  # noqa: BLE001 – never stops the start; the paths stay as they were
        pass
    directory.current = Path(args.case).resolve()
    directory.remember(Path(args.case))
    running: dict = {}

    def switch(folder: Path, create: bool) -> None:
        """Start Threadline on the other case, then close this one (its window, or its server in browser mode)."""
        options = (["--create"] if create else []) + (["--window"] if args.window else []) + (["--no-browser"] if args.no_browser else [])
        command = paths.relaunch_command(folder, options)
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
        subprocess.Popen(command, cwd=paths.working_dir(), creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def close() -> None:
            time.sleep(1.0)                  # let the answer reach the page first
            if picker is not None and picker.window is not None:
                picker.window.destroy()
            elif running.get("server") is not None:
                running["server"].should_exit = True
        threading.Thread(target=close, daemon=True).start()

    directory.switch = switch
    sock = bind_port(_data_dir() / "port")   # loopback only; the same port as last time when it is free
    port = sock.getsockname()[1]
    token = new_token()
    ui_dir = paths.ui_dir()
    picker = WindowPicker() if args.window else None
    app = create_app(case, token, {f"127.0.0.1:{port}", f"localhost:{port}"}, ui_dir, picker=picker, cases=directory, warm=True)
    # The token travels in the URL fragment, which browsers never send to the server or in a Referer.
    url = f"http://127.0.0.1:{port}/#t={token}"
    print(f"Threadline: {url}", flush=True)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    running["server"] = server
    try:
        if args.window:
            run_window(url, f"Threadline – {Path(args.case).name}", server, sock, picker)
            return
        if not args.no_browser:
            threading.Timer(0.8, webbrowser.open, args=(url,)).start()
        server.run(sockets=[sock])
    finally:
        case.close()


if __name__ == "__main__":
    main()
