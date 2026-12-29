#!/usr/bin/env python3
"""Localhost-only HTTP server for the Scientific Project Viewer desktop shell."""

from __future__ import annotations

import http.server
import json
import os
import secrets
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable

from .manager import DesktopProjectManager

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
import reference_atlas as _atlas  # noqa: E402

MAX_POST_BYTES = 128 * 1024
SOCKET_TIMEOUT_SEC = 15.0
DEFAULT_SHELL_HTML = Path(__file__).resolve().parent / "shell.html"

_PICK_LOCK = threading.Lock()


def pick_folder_dialog(initial_dir: str = "") -> str | None:
    """Open native OS folder picker in an isolated short-lived Python subprocess (STA-safe on Windows)."""
    helper = (
        "import json, pathlib, sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "init = sys.argv[1] if len(sys.argv) > 1 and pathlib.Path(sys.argv[1]).is_dir() else ''\n"
        "root = tk.Tk()\n"
        "root.withdraw()\n"
        "root.attributes('-topmost', True)\n"
        "root.update()\n"
        "chosen = filedialog.askdirectory(title='选择要审阅的论文目录（只读）', mustexist=True, initialdir=init or None)\n"
        "root.destroy()\n"
        "print(json.dumps({'path': chosen or ''}, ensure_ascii=False))\n"
    )
    if not _PICK_LOCK.acquire(blocking=False):
        return None
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        res = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", helper, initial_dir or ""],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            env=env,
            creationflags=creationflags,
        )
        if res.returncode != 0:
            return None
        for line in reversed((res.stdout or "").splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                val = str(obj.get("path") or "").strip()
                return val or None
            except json.JSONDecodeError:
                continue
        return None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        _PICK_LOCK.release()


def create_desktop_server(
    manager: DesktopProjectManager,
    shell_html_path: Path | None = None,
    pick_folder_fn: Callable[[str], str | None] | None = None,
    port: int = 0,
    on_shutdown_request: Callable[[], None] | None = None,
) -> tuple[http.server.ThreadingHTTPServer, str]:
    """Create a loopback-only ThreadingHTTPServer for the desktop shell and return (server, csrf_token)."""
    html_path = (shell_html_path or DEFAULT_SHELL_HTML).resolve()
    picker = pick_folder_fn or pick_folder_dialog
    csrf_token = secrets.token_urlsafe(24)

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self) -> None:
            super().setup()
            try:
                self.connection.settimeout(SOCKET_TIMEOUT_SEC)
            except OSError:
                pass

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _allowed_hosts(self) -> set[str]:
            p = self.server.server_port
            return {f"127.0.0.1:{p}", f"localhost:{p}"}

        def _allowed_origins(self) -> set[str]:
            p = self.server.server_port
            return {f"http://127.0.0.1:{p}", f"http://localhost:{p}"}

        def _check_host(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            return host in self._allowed_hosts()

        def _send_bytes(self, code: int, body: bytes, content_type: str, close: bool = False) -> None:
            if close:
                self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if close:
                self.send_header("Connection", "close")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _send_json(self, code: int, obj: dict[str, Any], close: bool = False) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, raw, "application/json; charset=utf-8", close=close)

        def _read_json_body(self) -> tuple[int, dict[str, Any] | None]:
            ctype = (self.headers.get("Content-Type") or "").lower()
            if "application/json" not in ctype:
                return 415, None
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                return 400, None
            if length < 0 or length > MAX_POST_BYTES:
                return 413, None
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return 400, None
            if not isinstance(data, dict):
                return 400, None
            return 200, data

        def do_GET(self) -> None:
            if not self._check_host():
                self._send_json(403, {"error": "forbidden_host"}, close=True)
                return

            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                try:
                    template = html_path.read_text(encoding="utf-8")
                except OSError:
                    self._send_json(500, {"error": "missing_shell_template"})
                    return
                boot = {
                    "csrfToken": csrf_token,
                    "initial": manager.get_state(),
                }
                safe_boot = json.dumps(boot, ensure_ascii=False).replace("</", "<\\/")
                rendered = template.replace("__SPV_DESKTOP_BOOT__", safe_boot)
                self._send_bytes(200, rendered.encode("utf-8"), "text/html; charset=utf-8")
                return

            if path == "/api/desktop/state":
                self._send_json(200, manager.get_state())
                return

            if path == "/api/desktop/atlas":
                token = (self.headers.get("X-SPV-Desktop-Token") or "").strip()
                if not secrets.compare_digest(token, csrf_token):
                    self._send_json(403, {"error": "invalid_csrf_token"})
                    return
                self._send_json(200, _atlas.dashboard())
                return

            if path == "/api/desktop/atlas/text":
                token = (self.headers.get("X-SPV-Desktop-Token") or "").strip()
                if not secrets.compare_digest(token, csrf_token):
                    self._send_json(403, {"error": "invalid_csrf_token"})
                    return
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                venue_q = (qs.get("venue") or [""])[0]
                section_q = (qs.get("section") or [""])[0]
                text_q = (qs.get("q") or [""])[0]
                try:
                    lim = int((qs.get("limit") or ["25"])[0])
                except ValueError:
                    lim = 25
                self._send_json(200, _atlas.search_text(venue=venue_q, section=section_q, q=text_q, limit=lim))
                return

            if path.startswith("/api/desktop/atlas/figure/"):
                token = (self.headers.get("X-SPV-Desktop-Token") or "").strip()
                if not secrets.compare_digest(token, csrf_token):
                    self._send_json(403, {"error": "invalid_csrf_token"})
                    return
                image = _atlas.figure_image(path[len("/api/desktop/atlas/figure/"):])
                if image:
                    self._send_bytes(200, image, "image/png")
                else:
                    self._send_json(404, {"error": "figure_unavailable"})
                return

            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            if not self._check_host():
                self._send_json(403, {"error": "forbidden_host"}, close=True)
                return

            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin not in self._allowed_origins():
                self._send_json(403, {"error": "forbidden_origin"}, close=True)
                return

            token = (self.headers.get("X-SPV-Desktop-Token") or "").strip()
            if not secrets.compare_digest(token, csrf_token):
                self._send_json(403, {"error": "invalid_csrf_token"}, close=True)
                return

            path = self.path.split("?", 1)[0]
            code, body = self._read_json_body()
            if code != 200 or body is None:
                self._send_json(code, {"error": "invalid_body"}, close=True)
                return

            if path == "/api/desktop/pick":
                cur = manager.get_state()["session"].get("root_path") or ""
                init_dir = str(Path(cur).parent) if cur and Path(cur).parent.is_dir() else ""
                chosen = picker(init_dir)
                if not chosen:
                    self._send_json(200, {"picked": False, "path": "", "state": manager.get_state()})
                    return
                if body.get("auto_open", True):
                    state = manager.open_project(chosen)
                    self._send_json(200, {"picked": True, "path": chosen, "state": state})
                else:
                    self._send_json(200, {"picked": True, "path": chosen, "state": manager.get_state()})
                return

            if path == "/api/desktop/open":
                target = str(body.get("path") or "")
                state = manager.open_project(target)
                self._send_json(200, state)
                return

            if path == "/api/desktop/cancel":
                state = manager.cancel_scan()
                self._send_json(200, state)
                return

            if path == "/api/desktop/rescan":
                state = manager.rescan_current()
                self._send_json(200, state)
                return

            if path == "/api/desktop/close_project":
                state = manager.close_project()
                self._send_json(200, state)
                return

            if path == "/api/desktop/recent/remove":
                target = str(body.get("path") or "")
                recent = manager.remove_recent(target)
                state = manager.get_state()
                state["recent"] = recent
                self._send_json(200, state)
                return

            if path == "/api/desktop/recent/stage":
                target = str(body.get("path") or "")
                stage = str(body.get("stage") or "")
                recent = manager.set_recent_stage(target, stage)
                state = manager.get_state()
                state["recent"] = recent
                self._send_json(200, state)
                return

            if path == "/api/desktop/meta":
                state = manager.update_active_meta(
                    project_id=str(body.get("project_id") or ""),
                    active_manuscript=str(body.get("active_manuscript") or ""),
                    active_version=str(body.get("active_version") or ""),
                    comment_count=body.get("comment_count") if isinstance(body.get("comment_count"), int) else None,
                    draft_count=body.get("draft_count") if isinstance(body.get("draft_count"), int) else None,
                )
                self._send_json(200, state)
                return

            if path == "/api/desktop/atlas":
                try:
                    action = str(body.get("action") or "")
                    if action == "annotate_figure":
                        self._send_json(200, _atlas.annotate_figure(body))
                    elif action == "save_venue_note":
                        self._send_json(200, _atlas.save_venue_note(body))
                    else:
                        raise ValueError("unknown_action")
                except (ValueError, OSError, KeyError, TypeError, FileNotFoundError):
                    self._send_json(400, {"error": "invalid_atlas_request"})
                return

            if path == "/api/desktop/shutdown":
                self._send_json(200, {"ok": True}, close=True)
                if on_shutdown_request is not None:
                    threading.Thread(target=on_shutdown_request, daemon=True).start()
                return

            self._send_json(404, {"error": "not_found"})

    class ReuseThreadingHTTPServer(http.server.ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    server = ReuseThreadingHTTPServer(("127.0.0.1", port), Handler)
    manager.desktop_origin = f"http://127.0.0.1:{server.server_port}"
    return server, csrf_token
