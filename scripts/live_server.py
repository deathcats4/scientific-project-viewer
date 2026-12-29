#!/usr/bin/env python3
"""Pure Python 3 stdlib localhost live server for scientific-project-viewer.

Security & reliability invariants:
- Binds strictly to 127.0.0.1.
- Enforces Host allowlist, strict Origin check, Content-Type, body size limit, and per-session CSRF token on writes.
- Never modifies target scientific project files; comments persist outside target repo by default
  (or to an explicit CLI --inbox path) via lock + revision check + same-dir atomic os.replace.
- Lightweight /api/ping computes cheap directory fingerprint without full text/image re-encoding.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import http.server
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Callable
from learning import Library
import academic_bridge as bridge
from project_overview import overview
from research import research
import reference_atlas as atlas
from venue_format import preview, read_venue

MAX_POST_BYTES = 512 * 1024
MAX_FINGERPRINT_FILES = 4000
PING_DEBOUNCE_SEC = 1.2
SOCKET_TIMEOUT_SEC = 15.0


def is_path_within(path: Path, root: Path) -> bool:
    """Return True if resolved path is equal to or inside resolved root (case-safe on Windows)."""
    try:
        p_res = os.path.normcase(str(path.resolve()))
        r_res = os.path.normcase(str(root.resolve()))
        return os.path.commonpath([p_res, r_res]) == r_res
    except (OSError, ValueError):
        return False


def resolve_project_file(root: Path, rel_path: str) -> Path | None:
    """Resolve a relative path strictly to an existing file inside project root."""
    raw = str(rel_path or "").strip().replace("\\", "/")
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return None
    cand = (root / raw).resolve()
    if not is_path_within(cand, root) or not cand.is_file():
        return None
    return cand


def reveal_in_file_manager(target: Path) -> bool:
    """Open the OS file manager highlighting target (read-only UI action, never shell=True)."""
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer.exe", f"/select,{str(target)}"])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target.parent)])
        return True
    except OSError:
        return False


def sanitize_comment_item(raw: Any) -> dict[str, Any] | None:
    """Validate and normalize one incoming comment payload item to prevent DOM XSS or malformed records."""
    if not isinstance(raw, dict):
        return None
    cid = raw.get("comment_id")
    body = raw.get("body")
    if not isinstance(cid, str) or not cid.strip() or len(cid) > 96:
        return None
    if not isinstance(body, str) or not body.strip() or len(body) > 16000:
        return None
    ttype = raw.get("target_type")
    if ttype not in ("paragraph", "figure", "document", "title", "heading", "section",
                     "range", "linked", "gap", "revision", "caption", "table", "cell"):
        return None

    def _safe_str(val: Any, max_len: int = 512) -> str:
        if val is None:
            return ""
        if not isinstance(val, str):
            val = str(val)
        return val[:max_len]

    def _safe_nonneg_int(val: Any, default: int | None = 0) -> int | None:
        if val is None:
            return default
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            return None
        return val

    item: dict[str, Any] = {
        "comment_id": cid.strip(),
        "target_type": ttype,
        "body": body.strip(),
        "intent": _safe_str(raw.get("intent"), 48),
        "file": _safe_str(raw.get("file"), 512),
        "created_at": _safe_str(raw.get("created_at"), 64),
    }
    if raw.get("updated_at"):
        item["updated_at"] = _safe_str(raw.get("updated_at"), 64)
    if raw.get("parent_comment_id"):
        item["parent_comment_id"] = _safe_str(raw.get("parent_comment_id"), 96)

    if ttype != "figure":
        p_idx = _safe_nonneg_int(raw.get("para_index"), 0)
        c_start = _safe_nonneg_int(raw.get("char_start"), 0)
        c_end = _safe_nonneg_int(raw.get("char_end"), 0)
        if p_idx is None or c_start is None or c_end is None:
            return None
        item.update(
            {
                "content_hash": _safe_str(raw.get("content_hash"), 64),
                "section_id": _safe_str(raw.get("section_id"), 64),
                "section_key": _safe_str(raw.get("section_key"), 128),
                "section_heading": _safe_str(raw.get("section_heading"), 256),
                "para_index": p_idx,
                "char_start": c_start,
                "char_end": c_end,
                "quote": _safe_str(raw.get("quote"), 512),
                "prefix": _safe_str(raw.get("prefix"), 128),
                "suffix": _safe_str(raw.get("suffix"), 128),
            }
        )
    else:
        fig = _safe_str(raw.get("figure"), 64).strip()
        if not fig:
            return None
        item["figure"] = fig

    if ttype in ("document", "section", "heading", "title"):
        for field in ("para_index", "char_start", "char_end"):
            item.pop(field)
    if ttype == "section":
        item["include_subsections"] = True
    if ttype in ("title", "heading") and raw.get("previous_heading"):
        item["previous_heading"] = _safe_str(raw["previous_heading"], 512)
    if ttype in ("linked", "range"):
        points = raw.get("points")
        if not isinstance(points, list) or not 2 <= len(points) <= 64:
            return None
        if ttype == "range" and len(points) != 2:
            return None
        item["points"] = []
        for point in points:
            if not isinstance(point, dict) or not isinstance(point.get("section_id"), str):
                return None
            index = _safe_nonneg_int(point.get("para_index"), None)
            if index is None or not point["section_id"]:
                return None
            anchor = {key: str(point.get(key, ""))[:limit] for key, limit in (
                ("section_id", 64), ("section_key", 128), ("section_heading", 256), ("quote", 512))}
            if ttype == "linked" and point.get("char_end"):
                start = _safe_nonneg_int(point.get("char_start"), None)
                end = _safe_nonneg_int(point.get("char_end"), None)
                if start is None or end is None or not 0 < end - start <= 512:
                    return None
                anchor.update(char_start=start, char_end=end,
                              prefix=str(point.get("prefix", ""))[:128],
                              suffix=str(point.get("suffix", ""))[:128])
            item["points"].append(dict(anchor, para_index=index))
    if ttype in ("cell", "revision"):
        for field in (("row", "column") if ttype == "cell" else ("diff_index",)):
            number = _safe_nonneg_int(raw.get(field), None)
            if number is None:
                return None
            item[field] = number
    if ttype == "revision":
        for field in ("before", "after", "baseline"):
            item[field] = _safe_str(raw.get(field), 1024)
        item.pop("para_index")
    if ttype == "figure" and "region" in raw:
        rect = raw["region"]
        if not isinstance(rect, list) or len(rect) != 4 or not all(
            type(n) is int and 0 <= n <= 10000 for n in rect
        ):
            return None
        x, y, w, h = rect
        if not w or not h or x + w > 10000 or y + h > 10000:
            return None
        item["region"] = rect
        if raw.get("figure_version"):
            item["figure_version"] = _safe_str(raw["figure_version"], 128)
    return item


def default_inbox_path(project_id: str) -> Path:
    """Compute default inbox path without side-effect directory creation (callers validate boundary first)."""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or tempfile.gettempdir()
    return Path(base) / "scientific-project-viewer" / "inbox" / f"review_inbox_{project_id}.json"


def _hash_git_baseline_state(root: Path, hasher: Any) -> None:
    """Include lightweight read-only .git ref/index stat metadata so git commits trigger hot refresh."""
    git_entry = root / ".git"
    if not git_entry.exists():
        return
    git_dir = git_entry
    if git_entry.is_file():
        try:
            raw = git_entry.read_text(encoding="utf-8", errors="ignore").strip()
            if raw.lower().startswith("gitdir:"):
                cand = Path(raw.split(":", 1)[1].strip())
                git_dir = cand if cand.is_absolute() else (root / cand)
        except OSError:
            return
    if not git_dir.is_dir():
        return

    head_path = git_dir / "HEAD"
    watch_paths = [head_path, git_dir / "index", git_dir / "packed-refs"]
    try:
        head_txt = head_path.read_text(encoding="utf-8", errors="ignore").strip()
        if head_txt.startswith("ref:"):
            ref_rel = head_txt.split(":", 1)[1].strip()
            watch_paths.append(git_dir / ref_rel)
    except OSError:
        pass

    for wp in watch_paths:
        try:
            st = wp.stat()
            hasher.update(f".git:{wp.name}|{st.st_mtime_ns}|{st.st_size}\n".encode("utf-8", errors="ignore"))
        except OSError:
            continue


def compute_cheap_fingerprint(
    root: Path,
    skip_dirs: set[str],
    extra_watch_paths: list[Path] | None = None,
) -> str:
    """Fast directory mtime/size fingerprint for /api/ping without reading large files or images."""
    hasher = hashlib.sha1()
    _hash_git_baseline_state(root, hasher)
    if extra_watch_paths:
        for wp in extra_watch_paths:
            try:
                if wp.is_file() and is_path_within(wp, root):
                    st = wp.stat()
                    rel_w = wp.resolve().relative_to(root.resolve()).as_posix()
                    hasher.update(f"watch:{rel_w}|{st.st_mtime_ns}|{st.st_size}\n".encode("utf-8", errors="ignore"))
            except (OSError, ValueError):
                continue
    count = 0
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if truncated:
            break
        dirnames[:] = sorted(
            d for d in dirnames if d not in skip_dirs and not (d.startswith(".") and d != ".bak")
        )
        filenames.sort()
        cur = Path(dirpath)
        for fname in filenames:
            p = cur / fname
            if p.is_symlink():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            rel = p.relative_to(root).as_posix()
            hasher.update(f"{rel}|{st.st_mtime_ns}|{st.st_size}\n".encode("utf-8", errors="ignore"))
            count += 1
            if count >= MAX_FINGERPRINT_FILES:
                hasher.update(b"__TRUNCATED__\n")
                truncated = True
                break
    return hasher.hexdigest()[:16]


def desktop_origin() -> str:
    origin = os.environ.get("SPV_DESKTOP_ORIGIN", "")
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})", origin)
    return origin if match and int(match[1]) <= 65535 else ""


class LiveWorkbenchState:
    def __init__(
        self,
        root: Path,
        inbox_path: Path,
        skip_dirs: set[str],
        analyze_fn: Callable[[Path], dict[str, Any]],
        payload_fn: Callable[[dict[str, Any]], dict[str, Any]],
        template_path: Path,
        diff_fn: Callable[[dict[str, Any], str, str, str], dict[str, Any]] | None = None,
    ) -> None:
        self.root = root.resolve()
        self.inbox_path = inbox_path.resolve()
        if is_path_within(self.inbox_path, self.root):
            raise ValueError(f"inbox_path must stay outside target project root: {self.inbox_path}")
        # Independent of the ephemeral HTTP port and never part of the Agent inbox.
        project = hashlib.sha256(os.path.normcase(str(self.root)).encode()).hexdigest()[:12]
        self.draft_path = self.inbox_path.with_name(self.inbox_path.name + "." + project + ".drafts.json")
        self.skip_dirs = skip_dirs
        self.analyze_fn = analyze_fn
        self.payload_fn = payload_fn
        self.template_path = template_path
        self.diff_fn = diff_fn
        self.asset_fn: Callable[[Path, str], tuple[bytes, str] | None] | None = None
        self.csrf_token = secrets.token_urlsafe(24)

        self._lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._last_fp_ts = 0.0
        self._cached_fp = ""
        self._snapshot_fp = ""
        self._snapshot_gen = 0
        self._snapshot_model: dict[str, Any] | None = None
        self._snapshot_payload: dict[str, Any] | None = None
        self._snapshot_html: str = ""
        self._asset_registry: dict[str, tuple[Path, str]] = {}
        self._watch_paths: list[Path] = []
        self._project_id: str = ""

        # Initialize snapshot once at boot
        self.get_snapshot(force=True)

    def get_fingerprint(self) -> str:
        now = time.monotonic()
        with self._lock:
            if self._cached_fp and (now - self._last_fp_ts) < PING_DEBOUNCE_SEC:
                return self._cached_fp
            watch = list(self._watch_paths)
        fp = compute_cheap_fingerprint(self.root, self.skip_dirs, extra_watch_paths=watch)
        with self._lock:
            self._cached_fp = fp
            self._last_fp_ts = time.monotonic()
            return fp

    def get_snapshot(self, force: bool = False) -> tuple[str, dict[str, Any], str]:
        with self._lock:
            watch0 = list(self._watch_paths)
        fp = compute_cheap_fingerprint(self.root, self.skip_dirs, extra_watch_paths=watch0)
        with self._lock:
            if not force and self._snapshot_payload is not None and fp == self._snapshot_fp:
                return self._snapshot_fp, self._snapshot_payload, self._snapshot_html

        with self._build_lock:
            with self._lock:
                watch1 = list(self._watch_paths)
            # Re-check after acquiring build lock so concurrent callers reuse fresh snapshot and never regress
            fp_latest = compute_cheap_fingerprint(self.root, self.skip_dirs, extra_watch_paths=watch1)
            with self._lock:
                if not force and self._snapshot_payload is not None and fp_latest == self._snapshot_fp:
                    return self._snapshot_fp, self._snapshot_payload, self._snapshot_html
                next_gen = self._snapshot_gen + 1

            try:
                model = self.analyze_fn(self.root, skip_image_embed=True)  # type: ignore[call-arg]
            except TypeError:
                model = self.analyze_fn(self.root)
            watch_new: list[Path] = []
            for e in model.get("active_list", []):
                if hasattr(e, "abs_path"):
                    watch_new.append(e.abs_path)
            for f in model.get("figures", []):
                if hasattr(f, "abs_path"):
                    watch_new.append(f.abs_path)
            lpath = (model.get("history") or {}).get("ledger_path")
            if lpath:
                watch_new.append(self.root / lpath)
            fp_latest = compute_cheap_fingerprint(self.root, self.skip_dirs, extra_watch_paths=watch_new)
            try:
                payload = self.payload_fn(model, live_asset_mode=True)  # type: ignore[call-arg]
            except TypeError:
                payload = self.payload_fn(model)
            asset_reg: dict[str, tuple[Path, str]] = {}
            raw_assets = payload.pop("_asset_registry", None)
            if isinstance(raw_assets, dict):
                for aid, entry in raw_assets.items():
                    if isinstance(entry, tuple) and len(entry) == 2:
                        ap, variant = entry
                        if isinstance(ap, Path) and is_path_within(ap, self.root):
                            asset_reg[str(aid)] = (ap.resolve(), str(variant))
            payload["live"] = {
                "desktop_origin": desktop_origin(),
                "enabled": True,
                "rev_token": fp_latest,
                "inbox_path": str(self.inbox_path),
                "csrf_token": self.csrf_token,
            }
            template = self.template_path.read_text(encoding="utf-8")
            if "/*SPV_LEARNING*/" in template:
                module = Path(__file__).resolve().parents[1] / "templates" / "learning.js"
                template = template.replace("/*SPV_LEARNING*/", "\n".join(
                    path.read_text(encoding="utf-8") for path in (
                        module, module.with_name("overview.js"), module.with_name("research.js"),
                        module.with_name("academic.js"), module.with_name("agent_review.js"),
                        module.with_name("atlas.js"),
                    )
                ))
            safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
            title = model["project_name"]
            if model["version_tag"]:
                title = f'{model["project_name"]} · {model["version_tag"]}'
            import html as _html

            rendered = template.replace("{{PAGE_TITLE}}", _html.escape(title)).replace("{{WORKBENCH_DATA}}", safe_json)

            with self._lock:
                self._cached_fp = fp_latest
                self._last_fp_ts = time.monotonic()
                self._snapshot_fp = fp_latest
                self._snapshot_gen = next_gen
                self._snapshot_model = model
                self._snapshot_payload = payload
                self._snapshot_html = rendered
                self._asset_registry = asset_reg
                self._watch_paths = watch_new
                self._project_id = str(payload.get("project_id", ""))
                return self._snapshot_fp, self._snapshot_payload, self._snapshot_html

    def get_asset_bytes(
        self,
        asset_id: str,
        if_none_match: str | None = None,
    ) -> tuple[int, bytes, str, str | None]:
        """Serve an allowlisted figure/snapshot asset strictly inside root, short-circuiting ETag before rendering."""
        with self._lock:
            entry = self._asset_registry.get(asset_id)
        if not entry:
            return 404, b'{"error":"asset_not_found"}', "application/json; charset=utf-8", None
        ap, variant = entry
        if not ap.is_file() or not is_path_within(ap, self.root):
            return 404, b'{"error":"asset_unavailable"}', "application/json; charset=utf-8", None
        try:
            st = ap.stat()
        except OSError:
            return 404, b'{"error":"asset_stat_failed"}', "application/json; charset=utf-8", None
        etag = f'"{asset_id}-{st.st_mtime_ns}-{st.st_size}"'
        if if_none_match and if_none_match == etag:
            ctype_guess, _ = mimetypes.guess_type(str(ap))
            return 304, b"", (ctype_guess or "application/octet-stream"), etag
        if self.asset_fn is not None:
            rendered = self.asset_fn(ap, variant)
            if rendered is not None:
                data, ctype = rendered
                return 200, data, ctype, etag
        try:
            raw = ap.read_bytes()
        except OSError:
            return 500, b'{"error":"asset_read_failed"}', "application/json; charset=utf-8", None
        ctype, _ = mimetypes.guess_type(str(ap))
        ctype = ctype or "application/octet-stream"
        return 200, raw, ctype, etag

    def get_arbitrary_diff(self, lang: str, from_rel: str, to_rel: str) -> tuple[int, dict[str, Any]]:
        if self.diff_fn is None:
            return 501, {"error": "diff_not_enabled"}
        self.get_snapshot(force=False)
        with self._lock:
            model = self._snapshot_model
        if model is None:
            return 500, {"error": "snapshot_unavailable"}
        try:
            res = self.diff_fn(model, lang, from_rel, to_rel)
        except ValueError as exc:
            return 400, {"error": str(exc)}
        return 200, res

    def drafts(self, incoming: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        """Keep delayed unload requests from replacing a newer draft snapshot."""
        with self._lock:
            path = self.draft_path
            if path.is_symlink() or is_path_within(path, self.root):
                return 403, {"error": "unsafe_draft_path"}
            current = {"stamp": 0, "items": []}
            try:
                if path.exists():
                    current = json.loads(path.read_text(encoding="utf-8"))
                    if (not isinstance(current, dict) or type(current.get("stamp")) is not int
                            or not isinstance(current.get("items"), list)):
                        return 409, {"error": "invalid_draft_file"}
                if incoming is None:
                    return 200, current
                stamp, items = incoming.get("stamp"), incoming.get("items")
                if type(stamp) is not int or not 0 < stamp < 2**53 or not isinstance(items, list):
                    return 400, {"error": "invalid_drafts"}
                if stamp <= current["stamp"]:
                    return 409, {"error": "newer_drafts", "stamp": current["stamp"]}
                clean = []
                for raw in items:
                    if not isinstance(raw, dict) or raw.get("slot") not in ("review", "figure", "edit"):
                        return 400, {"error": "invalid_draft"}
                    body = raw.get("body")
                    # Preserve whitespace and even over-limit text until the author shortens it.
                    item = sanitize_comment_item({**raw, "body": "draft"})
                    if not item or not isinstance(body, str) or (raw["slot"] == "figure" and not item.get("figure")):
                        return 400, {"error": "invalid_draft"}
                    clean.append(dict(item, slot=raw["slot"], body=body))
                path.parent.mkdir(parents=True, exist_ok=True)
                fd, name = tempfile.mkstemp(dir=path.parent, prefix=".spv_draft_")
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        json.dump({"stamp": stamp, "items": clean}, f, ensure_ascii=False)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(name, path)
                finally:
                    Path(name).unlink(missing_ok=True)
                return 200, {"stamp": stamp}
            except (OSError, ValueError):
                return 500, {"error": "draft_storage_failed"}

    def read_comments(self) -> tuple[int, dict[str, Any]]:
        with self._lock:
            return self._read_comments_unlocked()

    def _read_comments_unlocked(self) -> tuple[int, dict[str, Any]]:
        if not self.inbox_path.is_file():
            return 200, {"revision": 0, "comments": [], "inbox_path": str(self.inbox_path)}
        try:
            raw = json.loads(self.inbox_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return 500, {
                "error": "inbox_corrupted",
                "detail": str(exc),
                "inbox_path": str(self.inbox_path),
            }
        if not isinstance(raw, dict):
            return 500, {
                "error": "inbox_corrupted",
                "detail": "root_not_object",
                "inbox_path": str(self.inbox_path),
            }
        inbox_pid = str(raw.get("project_id") or "").strip()
        if inbox_pid and self._project_id and inbox_pid != self._project_id:
            return 409, {
                "error": "inbox_project_mismatch",
                "detail": f"inbox belongs to project {inbox_pid}, not {self._project_id}",
                "inbox_path": str(self.inbox_path),
            }
        raw_comments = raw.get("comments")
        if not isinstance(raw_comments, list):
            return 500, {
                "error": "inbox_corrupted",
                "detail": "comments_not_list",
                "inbox_path": str(self.inbox_path),
            }
        raw_rev = raw.get("revision", 0)
        if isinstance(raw_rev, bool) or not isinstance(raw_rev, int) or raw_rev < 0:
            return 500, {
                "error": "inbox_corrupted",
                "detail": "invalid_revision",
                "inbox_path": str(self.inbox_path),
            }
        comments: list[dict[str, Any]] = []
        for item in raw_comments:
            clean = sanitize_comment_item(item)
            if clean is not None:
                comments.append(clean)
        return 200, {"revision": raw_rev, "comments": comments, "inbox_path": str(self.inbox_path)}

    def write_comments(
        self,
        incoming_comments: list[dict[str, Any]],
        base_revision: int,
        project_meta: dict[str, str],
    ) -> tuple[int, dict[str, Any]]:
        """Persist comments atomically with strict optimistic concurrency check."""
        with self._lock:
            status, current = self._read_comments_unlocked()
            if status != 200:
                return status, current
            curr_rev = current["revision"]
            if base_revision != curr_rev:
                return 409, {
                    "error": "revision_conflict",
                    "revision": curr_rev,
                    "comments": current["comments"],
                    "inbox_path": str(self.inbox_path),
                }

            next_rev = curr_rev + 1
            doc = {
                "schema": "scientific-project-viewer.comments.v1",
                "revision": next_rev,
                "project_id": project_meta.get("project_id", ""),
                "project_name": project_meta.get("project_name", ""),
                "base_version": project_meta.get("version_tag", ""),
                "updated_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
                "comments": incoming_comments,
            }
            self.inbox_path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=".spv_inbox_", suffix=".tmp", dir=str(self.inbox_path.parent))
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, ensure_ascii=False, indent=2)
                    fh.flush()
                os.replace(tmp_path, self.inbox_path)
            except OSError as exc:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                return 500, {"error": f"write_failed: {exc}"}

            return 200, {
                "revision": next_rev,
                "comments": incoming_comments,
                "inbox_path": str(self.inbox_path),
            }


def create_live_server(state: LiveWorkbenchState, port: int = 0) -> http.server.ThreadingHTTPServer:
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

        def _send_bytes(
            self,
            code: int,
            body: bytes,
            content_type: str,
            etag: str | None = None,
            close: bool = False,
        ) -> None:
            if close:
                self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "frame-ancestors " + (desktop_origin() or "'none'"))
            if close:
                self.send_header("Connection", "close")
            if etag:
                self.send_header("ETag", etag)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _send_json(
            self,
            code: int,
            obj: dict[str, Any],
            etag: str | None = None,
            close: bool = False,
        ) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, raw, "application/json; charset=utf-8", etag=etag, close=close)

        def do_GET(self) -> None:
            if not self._check_host():
                self._send_json(403, {"error": "forbidden_host"})
                return

            path = self.path.split("?", 1)[0]
            if path == "/" or path == "/index.html":
                fp, _, html_text = state.get_snapshot(force=False)
                self._send_bytes(200, html_text.encode("utf-8"), "text/html; charset=utf-8", etag=f'"{fp}"')
                return

            if path == "/api/ping":
                fp = state.get_fingerprint()
                etag = f'"{fp}"'
                if self.headers.get("If-None-Match") == etag:
                    self._send_bytes(304, b"", "application/json; charset=utf-8", etag=etag)
                    return
                self._send_json(200, {"rev_token": fp}, etag=etag)
                return

            if path.startswith("/api/venue-page/"):
                if self.headers.get("X-SPV-Token") != state.csrf_token:
                    self._send_json(403, {"error": "invalid_csrf_token"})
                    return
                image = preview(state.root, path[len("/api/venue-page/"):])
                if image:
                    self._send_bytes(200, image, "image/jpeg")
                else:
                    self._send_json(404, {"error": "page_unavailable"})
                return

            if path.startswith("/api/atlas/figure/"):
                if self.headers.get("X-SPV-Token") != state.csrf_token:
                    self._send_json(403, {"error": "invalid_csrf_token"})
                    return
                image = atlas.figure_image(path[len("/api/atlas/figure/"):])
                if image:
                    self._send_bytes(200, image, "image/png")
                else:
                    self._send_json(404, {"error": "figure_unavailable"})
                return

            if path == "/api/atlas/text":
                if self.headers.get("X-SPV-Token") != state.csrf_token:
                    self._send_json(403, {"error": "invalid_csrf_token"})
                    return
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                venue_q = (qs.get("venue") or [""])[0]
                section_q = (qs.get("section") or [""])[0]
                text_q = (qs.get("q") or [""])[0]
                try:
                    lim = int((qs.get("limit") or ["20"])[0])
                except ValueError:
                    lim = 20
                self._send_json(200, atlas.search_text(venue=venue_q, section=section_q, q=text_q, limit=lim))
                return

            if path in ("/api/overview", "/api/research", "/api/academic", "/api/atlas"):
                if self.headers.get("X-SPV-Token") != state.csrf_token:
                    self._send_json(403, {"error": "invalid_csrf_token"})
                    return
                if path == "/api/academic":
                    self._send_json(200, bridge.dashboard(state.root))
                elif path == "/api/atlas":
                    self._send_json(200, atlas.dashboard())
                elif path == "/api/research":
                    _, snapshot, _ = state.get_snapshot(force=False)
                    self._send_json(200, research(state.root, snapshot["manuscripts"]))
                else:
                    self._send_json(200, overview(state.root))
                return
            if path == "/api/venue":
                self._send_json(200, read_venue(state.root, guide_only=True))
                return

            if path == "/api/learning":
                try:
                    data = Library(state.root).read()
                    data["venueFormat"] = read_venue(state.root)
                    venue = data["venueFormat"]
                    if venue and venue.get("comparison") and not venue["warnings"]:
                        _, snapshot, _ = state.get_snapshot(force=False)
                        active = {os.path.normcase(m["curr_rel"]) for m in snapshot["manuscripts"]}
                        if os.path.normcase(venue["files"]["draft"]["name"]) not in active:
                            venue["warnings"].append("当前主稿与核对稿不同")
                except (ValueError, OSError, KeyError, TypeError):
                    self._send_json(400, {"error": "library_unavailable"})
                    return
                self._send_json(200, data)
                return

            if path == "/api/state":
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                force = (qs.get("force") or [""])[0] == "1"
                fp, payload, _ = state.get_snapshot(force=force)
                etag = f'"{fp}"'
                if not force and self.headers.get("If-None-Match") == etag:
                    self._send_bytes(304, b"", "application/json; charset=utf-8", etag=etag)
                    return
                self._send_json(200, payload, etag=etag)
                return

            if path == "/api/drafts":
                code, resp = state.drafts()
                self._send_json(code, resp)
                return

            if path == "/api/comments":
                code, resp = state.read_comments()
                self._send_json(code, resp)
                return

            if path == "/api/asset":
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                aid = (qs.get("id") or [""])[0].strip()
                inm = self.headers.get("If-None-Match")
                code, raw_bytes, ctype, etag = state.get_asset_bytes(aid, if_none_match=inm)
                if code == 304:
                    self._send_bytes(304, b"", ctype, etag=etag)
                    return
                if code == 200 and "svg" in ctype.lower():
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(raw_bytes)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Content-Security-Policy", "sandbox")
                    if etag:
                        self.send_header("ETag", etag)
                    self.end_headers()
                    self.wfile.write(raw_bytes)
                    return
                self._send_bytes(code, raw_bytes, ctype, etag=etag)
                return

            if path == "/api/diff":
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                lang = (qs.get("lang") or [""])[0].strip()
                from_rel = (qs.get("from") or [""])[0].strip()
                to_rel = (qs.get("to") or [""])[0].strip()
                code, resp = state.get_arbitrary_diff(lang, from_rel, to_rel)
                self._send_json(code, resp)
                return

            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            if not self._check_host():
                self._send_json(403, {"error": "forbidden_host"}, close=True)
                return

            path = self.path.split("?", 1)[0]
            if path not in ("/api/comments", "/api/drafts", "/api/learning", "/api/academic", "/api/atlas", "/api/reveal"):
                self._send_json(404, {"error": "not_found"}, close=True)
                return

            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin not in self._allowed_origins():
                self._send_json(403, {"error": "forbidden_origin"}, close=True)
                return

            token = (self.headers.get("X-SPV-Token") or "").strip()
            if not secrets.compare_digest(token, state.csrf_token):
                self._send_json(403, {"error": "invalid_csrf_token"}, close=True)
                return

            ctype = (self.headers.get("Content-Type") or "").lower()
            if "application/json" not in ctype:
                self._send_json(415, {"error": "unsupported_media_type"}, close=True)
                return

            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"error": "invalid_content_length"}, close=True)
                return
            if length <= 0 or length > MAX_POST_BYTES:
                self._send_json(413, {"error": "payload_too_large"}, close=True)
                return

            raw_body = self.rfile.read(length)
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"error": "invalid_json"})
                return

            if path == "/api/reveal":
                if not isinstance(body, dict):
                    self._send_json(400, {"error": "invalid_reveal_request"})
                    return
                target = resolve_project_file(state.root, str(body.get("rel_path") or ""))
                if target is None:
                    self._send_json(404, {"error": "file_not_found"})
                    return
                if not reveal_in_file_manager(target):
                    self._send_json(500, {"error": "reveal_failed"})
                    return
                self._send_json(200, {"ok": True, "rel_path": target.relative_to(state.root).as_posix()})
                return
            if path == "/api/atlas":
                try:
                    if not isinstance(body, dict):
                        raise ValueError()
                    action = str(body.get("action") or "")
                    if action == "annotate_figure":
                        self._send_json(200, atlas.annotate_figure(body))
                    elif action == "save_venue_note":
                        self._send_json(200, atlas.save_venue_note(body))
                    else:
                        raise ValueError("unknown_action")
                except (ValueError, OSError, KeyError, TypeError, FileNotFoundError):
                    self._send_json(400, {"error": "invalid_atlas_request"})
                return
            if path == "/api/academic":
                try:
                    if not isinstance(body, dict):
                        raise ValueError()
                    if "enabled" in body:
                        result = {"enabled": bridge.enable(state.root, body["enabled"])}
                    else:
                        args = [body.get(k, "") for k in ("task", "group", "tool")]
                        if not all(isinstance(s, str) and len(s) <= 3000 for s in args):
                            raise ValueError()
                        result = bridge.plan(state.root, *args)
                    self._send_json(200, result)
                except (ValueError, OSError, KeyError, TypeError):
                    self._send_json(400, {"error": "invalid_bridge_request"})
                return
            if path == "/api/learning" and isinstance(body, dict):
                try:
                    library = Library(state.root)
                    if "adaptive" in body:
                        self._send_json(200, library.set_adaptive(body["adaptive"]))
                        return
                    if "capture" in body:
                        self._send_json(200, library.set_capture(body["capture"]))
                        return
                    row = library.save(body)
                except FileExistsError:
                    self._send_json(409, {"error": "refresh_first"})
                    return
                except (ValueError, OSError, KeyError, TypeError):
                    self._send_json(400, {"error": "invalid_learning_record"})
                    return
                self._send_json(200, {"id": row["id"], "revision": row["revision"]})
                return
            if path == "/api/drafts" and isinstance(body, dict):
                code, resp = state.drafts(body)
                self._send_json(code, resp)
                return
            if not isinstance(body, dict) or not isinstance(body.get("comments"), list):
                self._send_json(400, {"error": "invalid_comments_schema"})
                return

            base_rev = body.get("base_revision")
            if isinstance(base_rev, bool) or not isinstance(base_rev, int) or base_rev < 0:
                self._send_json(400, {"error": "invalid_base_revision"})
                return

            sanitized_comments: list[dict[str, Any]] = []
            for raw_item in body["comments"]:
                clean_item = sanitize_comment_item(raw_item)
                if clean_item is None:
                    self._send_json(400, {"error": "invalid_comment_item"})
                    return
                sanitized_comments.append(clean_item)

            _, payload, _ = state.get_snapshot(force=False)
            meta = {
                "project_id": str(payload.get("project_id", "")),
                "project_name": str(payload.get("project_name", "")),
                "version_tag": str(payload.get("version_tag", "")),
            }
            code, resp = state.write_comments(sanitized_comments, base_rev, meta)
            self._send_json(code, resp)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def run_live_server(
    state: LiveWorkbenchState,
    port: int = 0,
    open_browser: bool = False,
) -> int:
    server = create_live_server(state, port=port)
    actual_port = server.server_port
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"LIVE_URL={url}", flush=True)
    print(f"INBOX_PATH={state.inbox_path}", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
    return 0
