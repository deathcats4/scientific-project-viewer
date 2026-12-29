#!/usr/bin/env python3
"""Optional desktop entry point for Scientific Project Viewer (A1).

Usage:
    python -B -X utf8 desktop/app.py
    python -B -X utf8 desktop/app.py --root "fixtures/synthetic-paper"
    python -B -X utf8 desktop/app.py --mode headless
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from desktop.manager import DesktopProjectManager, default_desktop_state_dir
from desktop.server import create_desktop_server


def find_edge_executable() -> Path | None:
    """Locate Microsoft Edge on Windows for standalone WebView2/Chromium app-window launch."""
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def launch_edge_app_window(url: str, profile_dir: Path, window_size: str = "1440,920") -> subprocess.Popen[bytes] | None:
    edge = find_edge_executable()
    if edge is None:
        return None
    profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(edge),
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={window_size}",
        "--new-window",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=msEdgeSidebarV2",
    ]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scientific Project Viewer Desktop Shell (A1).")
    parser.add_argument("--root", default="", help="Optional initial paper project directory to open.")
    parser.add_argument(
        "--mode",
        choices=("auto", "edge", "browser", "headless"),
        default="auto",
        help="Window mode: auto (Edge standalone app window on Windows, else browser), edge, browser, or headless.",
    )
    parser.add_argument("--port", type=int, default=0, help="Localhost port for desktop shell (default: 0).")
    parser.add_argument("--state-dir", default="", help="Override desktop state directory (recent projects & profile).")
    parser.add_argument("--window-size", default="1440,920", help="Initial Edge app window size W,H.")
    args = parser.parse_args(argv)

    state_dir = Path(args.state_dir).expanduser().resolve() if args.state_dir else default_desktop_state_dir()
    manager = DesktopProjectManager(state_dir=state_dir)

    stop_event = threading.Event()

    def _request_stop() -> None:
        stop_event.set()

    server, _ = create_desktop_server(manager, port=args.port, on_shutdown_request=_request_stop)
    url = f"http://127.0.0.1:{server.server_port}/"

    def _handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_signal)
        except (ValueError, OSError):
            pass

    server_thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True)
    server_thread.start()

    if args.root:
        manager.open_project(args.root)

    print(f"DESKTOP_URL={url}", flush=True)
    print(f"STATE_DIR={state_dir}", flush=True)

    edge_proc: subprocess.Popen[bytes] | None = None
    try:
        mode = args.mode
        if mode in ("auto", "edge"):
            edge_proc = launch_edge_app_window(url, state_dir / "edge-profile", window_size=args.window_size)
            if edge_proc is None and mode == "edge":
                print("Error: Microsoft Edge executable not found on this machine.", file=sys.stderr)
                return 2
            if edge_proc is None and mode == "auto":
                webbrowser.open(url)
        elif mode == "browser":
            webbrowser.open(url)

        if edge_proc is not None:
            while not stop_event.is_set():
                if edge_proc.poll() is not None:
                    break
                stop_event.wait(timeout=0.25)
        else:
            while not stop_event.is_set():
                stop_event.wait(timeout=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        manager.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
