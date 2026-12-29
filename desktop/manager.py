#!/usr/bin/env python3
"""Project session lifecycle, recent projects store, and child-server manager for A1 desktop shell.

Design invariants:
- Strictly read-only with respect to target paper directories; all desktop state lives outside projects.
- Calls existing `scripts/scan_project.py --root <abs> --serve --port 0` via absolute paths.
- Only accepts verified loopback LIVE_URL values emitted by processes spawned by this manager.
- Isolates project switches via monotonic sequence tokens so cancelled or superseded scans never overwrite state.
- Only terminates subprocesses explicitly spawned and tracked by this manager instance.
"""

from __future__ import annotations

import atexit
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCAN_SCRIPT = REPO_ROOT / "scripts" / "scan_project.py"
MAX_RECENT_PROJECTS = 12
DEFAULT_STARTUP_TIMEOUT_SEC = 45.0
VALID_PROJECT_STAGES = ("", "初稿", "返修中", "在投", "已归档")


def default_desktop_state_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or str(Path.home())
    return Path(base) / "scientific-project-viewer" / "desktop-v1"


def compute_project_id(root: Path) -> str:
    """Match scripts/scan_project.py compute_project_id (12-char sha256 of normcase resolved path)."""
    return hashlib.sha256(os.path.normcase(str(root.resolve())).encode("utf-8", errors="ignore")).hexdigest()[:12]


def validate_loopback_url(raw_url: str) -> str | None:
    """Return normalized loopback http URL if and only if it points strictly to 127.0.0.1/localhost with a port."""
    text = (raw_url or "").strip()
    if not text:
        return None
    try:
        parsed = urllib.parse.urlsplit(text)
    except ValueError:
        return None
    if parsed.scheme != "http":
        return None
    if parsed.username or parsed.password:
        return None
    host = (parsed.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost"):
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if not port or not (1 <= port <= 65535):
        return None
    path = parsed.path or "/"
    return urllib.parse.urlunsplit(("http", f"{host}:{port}", path, "", ""))


def _norm_path_key(raw: str | Path) -> str:
    try:
        return os.path.normcase(str(Path(raw).resolve()))
    except OSError:
        return os.path.normcase(str(raw))


def _compute_parent_hints(entries: list[dict[str, Any]]) -> None:
    """Populate concise parent folder hints so same-named project folders are clearly distinguished."""
    name_counts = Counter(str(item.get("name") or "") for item in entries)
    parent_pairs = Counter(
        (str(item.get("name") or ""), Path(str(item.get("path") or "")).parent.name)
        for item in entries
    )
    for item in entries:
        p = Path(str(item.get("path") or ""))
        name = str(item.get("name") or p.name or str(p))
        parent = p.parent
        grand = parent.parent if parent != parent.parent else None
        if name_counts[name] > 1:
            if parent_pairs[(name, parent.name)] > 1 and grand and grand.name:
                hint = f"{grand.name} / {parent.name}"
            else:
                hint = parent.name or str(parent)
            item["duplicate_name"] = True
            item["parent_hint"] = hint
        else:
            item["duplicate_name"] = False
            item["parent_hint"] = parent.name or str(parent)


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class DesktopProjectManager:
    """Manages active project subprocess, switching/cancellation, recent list, and clean shutdown."""

    def __init__(
        self,
        state_dir: Path | None = None,
        scan_script: Path | None = None,
        python_exe: str | None = None,
        startup_timeout_sec: float = DEFAULT_STARTUP_TIMEOUT_SEC,
        register_atexit: bool = True,
    ) -> None:
        self.state_dir = (state_dir or default_desktop_state_dir()).resolve()
        self.recent_path = self.state_dir / "recent.json"
        self.scan_script = (scan_script or DEFAULT_SCAN_SCRIPT).resolve()
        self.python_exe = python_exe or sys.executable
        self.startup_timeout_sec = max(2.0, float(startup_timeout_sec))

        self._lock = threading.RLock()
        self.desktop_origin = ""
        self._switch_seq = 0
        self._owned_procs: dict[int, subprocess.Popen[str]] = {}
        self._active_proc: subprocess.Popen[str] | None = None
        self._scanning_proc: subprocess.Popen[str] | None = None
        self._closed = False

        self._session: dict[str, Any] = {
            "status": "idle",  # idle | scanning | ready | cancelled | error
            "switch_seq": 0,
            "root_path": "",
            "name": "",
            "parent_hint": "",
            "project_id": "",
            "live_url": "",
            "inbox_path": "",
            "active_manuscript": "",
            "active_version": "",
            "comment_count": 0,
            "draft_count": 0,
            "pid": None,
            "error_code": "",
            "error_message": "",
            "error_detail": "",
            "started_at": "",
        }
        self._last_attempted_path = ""
        self._recent: list[dict[str, Any]] = self._load_recent()
        if register_atexit:
            atexit.register(self.shutdown)

    # ------------------------------------------------------------------
    # Recent projects persistence (strictly outside any paper directory)
    # ------------------------------------------------------------------

    def _load_recent(self) -> list[dict[str, Any]]:
        if not self.recent_path.is_file():
            return []
        try:
            raw = json.loads(self.recent_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        items = raw.get("projects") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return []
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in items:
            if not isinstance(entry, dict):
                continue
            path_str = str(entry.get("path") or "").strip()
            if not path_str:
                continue
            key = _norm_path_key(path_str)
            if key in seen:
                continue
            seen.add(key)
            p = Path(path_str)
            stage = str(entry.get("stage") or "").strip()
            if stage not in VALID_PROJECT_STAGES:
                stage = ""
            cc = entry.get("comment_count")
            dc = entry.get("draft_count")
            cleaned.append(
                {
                    "path": path_str,
                    "name": str(entry.get("name") or p.name or path_str),
                    "project_id": str(entry.get("project_id") or ""),
                    "last_opened_at": str(entry.get("last_opened_at") or ""),
                    "active_manuscript": str(entry.get("active_manuscript") or ""),
                    "active_version": str(entry.get("active_version") or ""),
                    "stage": stage,
                    "comment_count": cc if isinstance(cc, int) and cc >= 0 else None,
                    "draft_count": dc if isinstance(dc, int) and dc >= 0 else None,
                }
            )
            if len(cleaned) >= MAX_RECENT_PROJECTS:
                break
        return cleaned

    def _save_recent_unlocked(self) -> None:
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "schema_version": 1,
                "updated_at": _now_iso(),
                "projects": self._recent[:MAX_RECENT_PROJECTS],
            }
            fd, tmp_name = tempfile.mkstemp(prefix=".recent_", suffix=".tmp", dir=str(self.state_dir))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False, indent=2)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, self.recent_path)
            except BaseException:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except OSError:
            pass

    def _record_recent_unlocked(self, root: Path, project_id: str, active_manuscript: str = "", active_version: str = "") -> None:
        resolved = str(root.resolve())
        key = _norm_path_key(resolved)
        prev_ms = active_manuscript
        prev_ver = active_version
        prev_stage = ""
        prev_cc: int | None = None
        prev_dc: int | None = None
        kept: list[dict[str, Any]] = []
        for item in self._recent:
            if _norm_path_key(item.get("path", "")) == key:
                if not prev_ms:
                    prev_ms = str(item.get("active_manuscript") or "")
                if not prev_ver:
                    prev_ver = str(item.get("active_version") or "")
                prev_stage = str(item.get("stage") or "")
                if isinstance(item.get("comment_count"), int):
                    prev_cc = item["comment_count"]
                if isinstance(item.get("draft_count"), int):
                    prev_dc = item["draft_count"]
                continue
            kept.append(item)
        entry = {
            "path": resolved,
            "name": root.name or resolved,
            "project_id": project_id,
            "last_opened_at": _now_iso(),
            "active_manuscript": prev_ms,
            "active_version": prev_ver,
            "stage": prev_stage if prev_stage in VALID_PROJECT_STAGES else "",
            "comment_count": prev_cc,
            "draft_count": prev_dc,
        }
        self._recent = [entry] + kept[: MAX_RECENT_PROJECTS - 1]
        self._save_recent_unlocked()

    def list_recent(self) -> list[dict[str, Any]]:
        with self._lock:
            out: list[dict[str, Any]] = []
            active_key = _norm_path_key(self._session["root_path"]) if self._session.get("root_path") else ""
            for item in self._recent:
                p = Path(item["path"])
                exists = p.is_dir()
                copy_item = dict(item)
                copy_item["exists"] = exists
                copy_item["is_active"] = bool(active_key and _norm_path_key(item["path"]) == active_key)
                out.append(copy_item)
            _compute_parent_hints(out)
            return out

    def remove_recent(self, raw_path: str) -> list[dict[str, Any]]:
        key = _norm_path_key(raw_path)
        with self._lock:
            self._recent = [item for item in self._recent if _norm_path_key(item.get("path", "")) != key]
            self._save_recent_unlocked()
        return self.list_recent()

    def set_recent_stage(self, raw_path: str, stage: str) -> list[dict[str, Any]]:
        clean_stage = str(stage or "").strip()
        if clean_stage not in VALID_PROJECT_STAGES:
            clean_stage = ""
        key = _norm_path_key(raw_path)
        with self._lock:
            changed = False
            for item in self._recent:
                if _norm_path_key(item.get("path", "")) == key:
                    if item.get("stage", "") != clean_stage:
                        item["stage"] = clean_stage
                        changed = True
                    break
            if changed:
                self._save_recent_unlocked()
        return self.list_recent()

    # ------------------------------------------------------------------
    # Subprocess ownership & termination
    # ------------------------------------------------------------------

    def owned_pids(self) -> list[int]:
        with self._lock:
            alive: list[int] = []
            for pid, proc in list(self._owned_procs.items()):
                if proc.poll() is None:
                    alive.append(pid)
                else:
                    self._owned_procs.pop(pid, None)
            return alive

    def _terminate_proc(self, proc: subprocess.Popen[str] | None) -> None:
        if proc is None:
            return
        pid = proc.pid
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=1.2)
                    except subprocess.TimeoutExpired:
                        pass
        except OSError:
            pass
        finally:
            for pipe in (proc.stdout, proc.stderr, proc.stdin):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
            with self._lock:
                self._owned_procs.pop(pid, None)
                if self._active_proc is proc:
                    self._active_proc = None
                if self._scanning_proc is proc:
                    self._scanning_proc = None

    def _stop_current_procs_unlocked(self) -> list[subprocess.Popen[str]]:
        procs: list[subprocess.Popen[str]] = []
        if self._scanning_proc is not None:
            procs.append(self._scanning_proc)
            self._scanning_proc = None
        if self._active_proc is not None and self._active_proc not in procs:
            procs.append(self._active_proc)
            self._active_proc = None
        return procs

    # ------------------------------------------------------------------
    # State snapshot & metadata updates
    # ------------------------------------------------------------------

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            # Detect unexpected child exit while in ready state
            if self._session["status"] == "ready" and self._active_proc is not None:
                rc = self._active_proc.poll()
                if rc is not None:
                    self._owned_procs.pop(self._active_proc.pid, None)
                    self._active_proc = None
                    self._session.update(
                        {
                            "status": "error",
                            "live_url": "",
                            "pid": None,
                            "error_code": "server_exited",
                            "error_message": f"本地审阅服务已退出（退出码 {rc}），请重新扫描或重选目录。",
                            "error_detail": f"exit_code={rc}",
                        }
                    )
            recent = self.list_recent()
            snap = dict(self._session)
            if snap.get("root_path"):
                matched = next((r for r in recent if _norm_path_key(r["path"]) == _norm_path_key(snap["root_path"])), None)
                if matched:
                    snap["parent_hint"] = matched.get("parent_hint", snap.get("parent_hint", ""))
                    snap["duplicate_name"] = bool(matched.get("duplicate_name"))
                else:
                    p = Path(snap["root_path"])
                    snap["parent_hint"] = p.parent.name or str(p.parent)
                    snap["duplicate_name"] = False
            else:
                snap["duplicate_name"] = False
            snap["last_attempted_path"] = self._last_attempted_path
            return {
                "session": snap,
                "recent": recent,
            }

    def update_active_meta(
        self,
        project_id: str,
        active_manuscript: str = "",
        active_version: str = "",
        comment_count: int | None = None,
        draft_count: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._session["status"] != "ready":
                return self.get_state()
            if project_id and self._session.get("project_id") and project_id != self._session["project_id"]:
                return self.get_state()
            if active_manuscript:
                self._session["active_manuscript"] = str(active_manuscript)[:256]
            if active_version:
                self._session["active_version"] = str(active_version)[:64]
            if isinstance(comment_count, int) and comment_count >= 0:
                self._session["comment_count"] = comment_count
            if isinstance(draft_count, int) and draft_count >= 0:
                self._session["draft_count"] = draft_count
            if self._session.get("root_path"):
                key = _norm_path_key(self._session["root_path"])
                changed = False
                for item in self._recent:
                    if _norm_path_key(item.get("path", "")) == key:
                        if active_manuscript and item.get("active_manuscript") != self._session["active_manuscript"]:
                            item["active_manuscript"] = self._session["active_manuscript"]
                            changed = True
                        if active_version and item.get("active_version") != self._session["active_version"]:
                            item["active_version"] = self._session["active_version"]
                            changed = True
                        if isinstance(comment_count, int) and comment_count >= 0 and item.get("comment_count") != comment_count:
                            item["comment_count"] = comment_count
                            changed = True
                        if isinstance(draft_count, int) and draft_count >= 0 and item.get("draft_count") != draft_count:
                            item["draft_count"] = draft_count
                            changed = True
                        break
                if changed:
                    self._save_recent_unlocked()
        return self.get_state()

    # ------------------------------------------------------------------
    # Opening, switching, cancelling, rescanning, shutting down
    # ------------------------------------------------------------------

    def open_project(self, raw_path: str) -> dict[str, Any]:
        cleaned = (raw_path or "").strip().strip('"').strip("'")
        with self._lock:
            if self._closed:
                return self.get_state()
            self._switch_seq += 1
            seq = self._switch_seq
            self._last_attempted_path = cleaned
            procs_to_stop = self._stop_current_procs_unlocked()

        for p in procs_to_stop:
            self._terminate_proc(p)

        if not cleaned:
            return self._set_error(seq, "", "empty_path", "未提供论文目录路径，请选择一个本地文件夹。")

        try:
            target = Path(cleaned).expanduser().resolve()
        except OSError as exc:
            return self._set_error(seq, cleaned, "invalid_path", "目录路径无法解析，请重新选择目录。", str(exc))

        if not target.exists():
            return self._set_error(
                seq,
                str(target),
                "missing_directory",
                f"目录不存在或已被移动：{target.name or target}",
                str(target),
            )
        if not target.is_dir():
            return self._set_error(
                seq,
                str(target),
                "not_a_directory",
                "所选路径不是文件夹，请选择论文项目目录。",
                str(target),
            )
        if not self.scan_script.is_file():
            return self._set_error(
                seq,
                str(target),
                "missing_scanner",
                "未找到核心扫描脚本 scripts/scan_project.py。",
                str(self.scan_script),
            )

        project_id = compute_project_id(target)
        parent_hint = target.parent.name or str(target.parent)

        with self._lock:
            if seq != self._switch_seq or self._closed:
                return self.get_state()
            self._session.update(
                {
                    "status": "scanning",
                    "switch_seq": seq,
                    "root_path": str(target),
                    "name": target.name or str(target),
                    "parent_hint": parent_hint,
                    "project_id": project_id,
                    "live_url": "",
                    "inbox_path": "",
                    "active_manuscript": "",
                    "active_version": "",
                    "comment_count": 0,
                    "draft_count": 0,
                    "pid": None,
                    "error_code": "",
                    "error_message": "",
                    "error_detail": "",
                    "started_at": _now_iso(),
                }
            )

        cmd = [
            self.python_exe,
            "-B",
            "-X",
            "utf8",
            str(self.scan_script),
            "--root",
            str(target),
            "--serve",
            "--port",
            "0",
        ]
        env = os.environ.copy()
        env["SPV_DESKTOP_ORIGIN"] = self.desktop_origin
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(self.scan_script.parent.parent),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=creationflags,
            )
        except OSError as exc:
            return self._set_error(seq, str(target), "spawn_failed", "无法启动本地扫描服务，请检查 Python 运行环境。", str(exc))

        with self._lock:
            if seq != self._switch_seq or self._closed:
                stale = True
            else:
                stale = False
                self._owned_procs[proc.pid] = proc
                self._scanning_proc = proc
                self._session["pid"] = proc.pid

        if stale:
            self._terminate_proc(proc)
            return self.get_state()

        worker = threading.Thread(
            target=self._watch_startup,
            args=(seq, proc, target, project_id),
            name=f"spv-scan-{seq}",
            daemon=True,
        )
        worker.start()
        return self.get_state()

    def _watch_startup(self, seq: int, proc: subprocess.Popen[str], target: Path, project_id: str) -> None:
        stderr_lines: list[str] = []

        def _drain_stderr() -> None:
            if proc.stderr is None:
                return
            try:
                for line in proc.stderr:
                    if len(stderr_lines) < 40:
                        stderr_lines.append(line.rstrip())
            except OSError:
                pass

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()

        live_url = ""
        inbox_path = ""
        deadline = time.monotonic() + self.startup_timeout_sec
        timed_out = False

        def _timeout_guard() -> None:
            nonlocal timed_out
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
            with self._lock:
                still_waiting = (
                    seq == self._switch_seq
                    and self._scanning_proc is proc
                    and self._session.get("status") == "scanning"
                )
            if still_waiting:
                timed_out = True
                self._terminate_proc(proc)

        guard_thread = threading.Thread(target=_timeout_guard, daemon=True)
        guard_thread.start()

        if proc.stdout is not None:
            try:
                for raw_line in proc.stdout:
                    with self._lock:
                        if seq != self._switch_seq or self._closed:
                            break
                    line = raw_line.strip()
                    if line.startswith("LIVE_URL="):
                        live_url = line.split("=", 1)[1].strip()
                    elif line.startswith("INBOX_PATH="):
                        inbox_path = line.split("=", 1)[1].strip()
                    if live_url and inbox_path:
                        break
            except OSError:
                pass

        with self._lock:
            is_current = seq == self._switch_seq and not self._closed

        if not is_current:
            self._terminate_proc(proc)
            return

        if live_url and inbox_path:
            validated_url = validate_loopback_url(live_url)
            if not validated_url:
                self._terminate_proc(proc)
                self._set_error(
                    seq,
                    str(target),
                    "invalid_loopback_url",
                    "扫描服务返回了非本机回环地址，已拒绝加载。",
                    live_url,
                )
                return

            with self._lock:
                if seq != self._switch_seq or self._closed:
                    stale = True
                else:
                    stale = False
                    self._scanning_proc = None
                    self._active_proc = proc
                    self._record_recent_unlocked(target, project_id)
                    self._session.update(
                        {
                            "status": "ready",
                            "switch_seq": seq,
                            "root_path": str(target),
                            "name": target.name or str(target),
                            "project_id": project_id,
                            "live_url": validated_url,
                            "inbox_path": inbox_path,
                            "pid": proc.pid,
                            "error_code": "",
                            "error_message": "",
                            "error_detail": "",
                        }
                    )
            if stale:
                self._terminate_proc(proc)
                return

            # Keep draining stdout in background so child server never blocks on stdout pipe buffer.
            def _drain_stdout() -> None:
                if proc.stdout is None:
                    return
                try:
                    for _ in proc.stdout:
                        pass
                except OSError:
                    pass

            threading.Thread(target=_drain_stdout, daemon=True).start()
            return

        # Startup failed before yielding LIVE_URL + INBOX_PATH
        err_thread.join(timeout=0.5)
        rc = proc.poll()
        self._terminate_proc(proc)
        detail = "\n".join(stderr_lines[-12:]).strip()
        if timed_out:
            self._set_error(
                seq,
                str(target),
                "startup_timeout",
                f"扫描超时（超过 {int(self.startup_timeout_sec)} 秒），请重试或检查目录体积。",
                detail,
            )
        else:
            code_hint = f"（退出码 {rc}）" if rc is not None else ""
            self._set_error(
                seq,
                str(target),
                "scan_failed",
                f"扫描项目失败{code_hint}，请确认目录可读后重试或重选目录。",
                detail or f"exit_code={rc}",
            )

    def _set_error(
        self,
        seq: int,
        root_path: str,
        code: str,
        message: str,
        detail: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            if seq != self._switch_seq:
                return self.get_state()
            name = Path(root_path).name if root_path else ""
            parent_hint = Path(root_path).parent.name if root_path else ""
            self._session.update(
                {
                    "status": "error",
                    "switch_seq": seq,
                    "root_path": root_path,
                    "name": name,
                    "parent_hint": parent_hint,
                    "project_id": "",
                    "live_url": "",
                    "inbox_path": "",
                    "active_manuscript": "",
                    "active_version": "",
                    "comment_count": 0,
                    "draft_count": 0,
                    "pid": None,
                    "error_code": code,
                    "error_message": message,
                    "error_detail": detail[:2000],
                }
            )
        return self.get_state()

    def cancel_scan(self) -> dict[str, Any]:
        with self._lock:
            self._switch_seq += 1
            seq = self._switch_seq
            procs_to_stop = self._stop_current_procs_unlocked()
            prev_root = self._session.get("root_path") or self._last_attempted_path
            prev_name = Path(prev_root).name if prev_root else ""
            self._session.update(
                {
                    "status": "cancelled",
                    "switch_seq": seq,
                    "root_path": prev_root,
                    "name": prev_name,
                    "project_id": "",
                    "live_url": "",
                    "inbox_path": "",
                    "active_manuscript": "",
                    "active_version": "",
                    "comment_count": 0,
                    "draft_count": 0,
                    "pid": None,
                    "error_code": "cancelled",
                    "error_message": "已取消本次扫描，可以重新选择目录或再次尝试。",
                    "error_detail": "",
                }
            )
        for p in procs_to_stop:
            self._terminate_proc(p)
        return self.get_state()

    def close_project(self) -> dict[str, Any]:
        with self._lock:
            self._switch_seq += 1
            seq = self._switch_seq
            procs_to_stop = self._stop_current_procs_unlocked()
            self._session.update(
                {
                    "status": "idle",
                    "switch_seq": seq,
                    "root_path": "",
                    "name": "",
                    "parent_hint": "",
                    "project_id": "",
                    "live_url": "",
                    "inbox_path": "",
                    "active_manuscript": "",
                    "active_version": "",
                    "comment_count": 0,
                    "draft_count": 0,
                    "pid": None,
                    "error_code": "",
                    "error_message": "",
                    "error_detail": "",
                    "started_at": "",
                }
            )
        for p in procs_to_stop:
            self._terminate_proc(p)
        return self.get_state()

    def rescan_current(self) -> dict[str, Any]:
        with self._lock:
            target = self._session.get("root_path") or self._last_attempted_path
        if not target:
            return self.get_state()
        return self.open_project(target)

    def wait_until_settled(self, timeout: float = 20.0) -> dict[str, Any]:
        """Helper for CLI/tests: wait until scanning transitions to ready/error/cancelled/idle."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = self.get_state()
            if st["session"]["status"] != "scanning":
                return st
            time.sleep(0.05)
        return self.get_state()

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._switch_seq += 1
            procs = list(self._owned_procs.values())
            self._active_proc = None
            self._scanning_proc = None
        for proc in procs:
            self._terminate_proc(proc)
