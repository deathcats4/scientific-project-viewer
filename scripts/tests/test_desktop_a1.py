#!/usr/bin/env python3
"""Unit and real-integration tests for A1 desktop shell & project switching."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from desktop.manager import DesktopProjectManager, validate_loopback_url
from desktop.server import create_desktop_server

FIXTURE_DIR = REPO_ROOT / "fixtures" / "synthetic-paper"


def _dir_manifest(root: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        cur = Path(dirpath)
        for fname in filenames:
            p = cur / fname
            rel = p.relative_to(root).as_posix()
            manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return manifest


def _http_json(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    data = None
    req_headers = dict(headers or {})
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return exc.code, payload


def _http_bytes(url: str) -> tuple[int, bytes, str]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, resp.read(), resp.headers.get("Content-Type", "")


class TestDesktopA1(unittest.TestCase):
    def test_validate_loopback_url_strict(self) -> None:
        self.assertEqual(validate_loopback_url("http://127.0.0.1:51234/"), "http://127.0.0.1:51234/")
        self.assertEqual(validate_loopback_url("http://localhost:8080"), "http://localhost:8080/")
        self.assertIsNone(validate_loopback_url(""))
        self.assertIsNone(validate_loopback_url("https://127.0.0.1:51234/"))
        self.assertIsNone(validate_loopback_url("http://192.168.1.2:51234/"))
        self.assertIsNone(validate_loopback_url("http://example.com:8080/"))
        self.assertIsNone(validate_loopback_url("http://127.0.0.1/"))
        self.assertIsNone(validate_loopback_url("http://user:pass@127.0.0.1:8080/"))
        self.assertIsNone(validate_loopback_url("file:///C:/Windows/win.ini"))

    def test_desktop_server_security_guards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr = DesktopProjectManager(state_dir=Path(td) / "state", register_atexit=False)
            server, csrf = create_desktop_server(mgr, pick_folder_fn=lambda _: None)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                code, st = _http_json(f"{base}/api/desktop/state")
                self.assertEqual(code, 200)
                self.assertEqual(st["session"]["status"], "idle")
                self.assertEqual(mgr.desktop_origin, base)
                with urllib.request.urlopen(base, timeout=5) as response:
                    self.assertEqual(response.headers["Content-Security-Policy"], "frame-ancestors 'none'")

                # Missing CSRF token -> 403
                code, _ = _http_json(
                    f"{base}/api/desktop/open",
                    method="POST",
                    body={"path": td},
                    headers={"Origin": base},
                )
                self.assertEqual(code, 403)

                # Foreign Origin -> 403
                code, _ = _http_json(
                    f"{base}/api/desktop/open",
                    method="POST",
                    body={"path": td},
                    headers={"Origin": "http://evil.example", "X-SPV-Desktop-Token": csrf},
                )
                self.assertEqual(code, 403)

                # Valid CSRF + Origin + missing path -> structured error
                code, res = _http_json(
                    f"{base}/api/desktop/open",
                    method="POST",
                    body={"path": str(Path(td) / "no_such_dir")},
                    headers={"Origin": base, "X-SPV-Desktop-Token": csrf},
                )
                self.assertEqual(code, 200)
                self.assertEqual(res["session"]["status"], "error")
                self.assertEqual(res["session"]["error_code"], "missing_directory")
            finally:
                server.shutdown()
                server.server_close()
                mgr.shutdown()

    def test_cancel_during_scan_and_reject_non_loopback_and_process_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            dummy_project = td_path / "demo_dir"
            dummy_project.mkdir()

            # Slow fake scanner to test mid-scan cancel cleanly
            slow_scanner = td_path / "slow_scan.py"
            slow_scanner.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")

            # Unrelated external Python process that manager MUST NOT touch
            unrelated = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            mgr = DesktopProjectManager(
                state_dir=td_path / "state",
                scan_script=slow_scanner,
                startup_timeout_sec=15.0,
                register_atexit=False,
            )
            try:
                st = mgr.open_project(str(dummy_project))
                self.assertEqual(st["session"]["status"], "scanning")
                self.assertEqual(len(mgr.owned_pids()), 1)

                cancelled = mgr.cancel_scan()
                self.assertEqual(cancelled["session"]["status"], "cancelled")
                self.assertEqual(mgr.owned_pids(), [])
                self.assertIsNone(unrelated.poll(), "Unrelated process must remain alive")

                # Malicious non-loopback LIVE_URL must be rejected and killed
                bad_scanner = td_path / "bad_scan.py"
                bad_scanner.write_text(
                    "import time\nprint('LIVE_URL=http://example.com:8080/', flush=True)\n"
                    "print('INBOX_PATH=/tmp/x.json', flush=True)\ntime.sleep(10)\n",
                    encoding="utf-8",
                )
                mgr2 = DesktopProjectManager(
                    state_dir=td_path / "state2",
                    scan_script=bad_scanner,
                    startup_timeout_sec=10.0,
                    register_atexit=False,
                )
                try:
                    mgr2.open_project(str(dummy_project))
                    settled = mgr2.wait_until_settled(timeout=10.0)
                    self.assertEqual(settled["session"]["status"], "error")
                    self.assertEqual(settled["session"]["error_code"], "invalid_loopback_url")
                    self.assertEqual(mgr2.owned_pids(), [])
                finally:
                    mgr2.shutdown()
            finally:
                mgr.shutdown()
                self.assertIsNone(unrelated.poll(), "Shutdown must only kill manager-owned processes")
                unrelated.terminate()
                try:
                    unrelated.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    unrelated.kill()

    def test_same_name_chinese_space_projects_isolation_reopen_and_readonly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            proj_a = td_path / "测试目录 甲" / "同名 合成论文"
            proj_b = td_path / "测试目录 乙" / "同名 合成论文"
            shutil.copytree(FIXTURE_DIR, proj_a)
            shutil.copytree(FIXTURE_DIR, proj_b)

            manifest_a_before = _dir_manifest(proj_a)
            manifest_b_before = _dir_manifest(proj_b)

            state_dir = td_path / "desktop_state"
            mgr = DesktopProjectManager(state_dir=state_dir, register_atexit=False)
            inbox_a_path: Path | None = None
            draft_a_path: Path | None = None
            try:
                # 1. Open Project A
                mgr.open_project(str(proj_a))
                st_a = mgr.wait_until_settled(timeout=25.0)
                self.assertEqual(st_a["session"]["status"], "ready", st_a)
                url_a = st_a["session"]["live_url"].rstrip("/")
                inbox_a_path = Path(st_a["session"]["inbox_path"])
                self.assertFalse(str(inbox_a_path).startswith(str(proj_a.resolve())))

                # Fetch live state & force rescan (?force=1)
                code, payload_a = _http_json(f"{url_a}/api/state?force=1")
                self.assertEqual(code, 200)
                self.assertFalse(payload_a["live"]["desktop_origin"])
                with urllib.request.urlopen(url_a, timeout=5) as response:
                    self.assertEqual(response.headers["Content-Security-Policy"], "frame-ancestors 'none'")
                csrf_a = payload_a["live"]["csrf_token"]
                ms_a = payload_a["manuscripts"][0]
                sec_a = ms_a["sections"][0]

                # 2. Save 1 uncommitted draft AND 1 formal comment in Project A
                draft_item = {
                    "comment_id": "draft_only_a1",
                    "slot": "review",
                    "target_type": "paragraph",
                    "file": ms_a["curr_rel"],
                    "section_id": sec_a["id"],
                    "section_key": sec_a.get("key", ""),
                    "section_heading": sec_a.get("heading", ""),
                    "para_index": 0,
                    "char_start": 0,
                    "char_end": 6,
                    "quote": "sample",
                    "body": "项目A未提交草稿内容",
                    "intent": "核实数据",
                    "created_at": "2026-12-29T14:30:00+08:00",
                }
                code, d_resp = _http_json(
                    f"{url_a}/api/drafts",
                    method="POST",
                    body={"stamp": 1001, "items": [draft_item]},
                    headers={"Origin": url_a, "X-SPV-Token": csrf_a},
                )
                self.assertEqual(code, 200, d_resp)
                self.assertEqual(d_resp["stamp"], 1001)

                formal_item = {
                    "comment_id": "formal_a1",
                    "target_type": "paragraph",
                    "file": ms_a["curr_rel"],
                    "section_id": sec_a["id"],
                    "section_key": sec_a.get("key", ""),
                    "section_heading": sec_a.get("heading", ""),
                    "para_index": 0,
                    "char_start": 0,
                    "char_end": 6,
                    "quote": "sample",
                    "body": "项目A正式批注内容",
                    "intent": "重写",
                    "created_at": "2026-12-29T14:31:00+08:00",
                }
                code, c_resp = _http_json(
                    f"{url_a}/api/comments",
                    method="POST",
                    body={"base_revision": 0, "comments": [formal_item]},
                    headers={"Origin": url_a, "X-SPV-Token": csrf_a},
                )
                self.assertEqual(code, 200, c_resp)
                self.assertEqual(len(c_resp["comments"]), 1)

                # Confirm draft is NOT in formal inbox JSON on disk
                inbox_disk = json.loads(inbox_a_path.read_text(encoding="utf-8"))
                self.assertEqual([c["comment_id"] for c in inbox_disk["comments"]], ["formal_a1"])

                # 3. Switch to same-named Project B
                pid_a = st_a["session"]["pid"]
                mgr.open_project(str(proj_b))
                st_b = mgr.wait_until_settled(timeout=25.0)
                self.assertEqual(st_b["session"]["status"], "ready", st_b)
                self.assertNotEqual(st_b["session"]["project_id"], st_a["session"]["project_id"])
                self.assertNotEqual(st_b["session"]["pid"], pid_a)
                self.assertEqual(mgr.owned_pids(), [st_b["session"]["pid"]])

                # Recent list disambiguates duplicate folder names
                recent = st_b["recent"]
                self.assertEqual(len(recent), 2)
                self.assertTrue(all(r["duplicate_name"] for r in recent))
                self.assertEqual({r["parent_hint"] for r in recent}, {"测试目录 甲", "测试目录 乙"})

                # Project B sees ZERO drafts and ZERO formal comments from Project A
                url_b = st_b["session"]["live_url"].rstrip("/")
                code, drafts_b = _http_json(f"{url_b}/api/drafts")
                self.assertEqual(code, 200)
                self.assertEqual(drafts_b["items"], [])
                code, comments_b = _http_json(f"{url_b}/api/comments")
                self.assertEqual(code, 200)
                self.assertEqual(comments_b["comments"], [])

                # 4. Rapid consecutive switch: A -> B -> A without waiting
                mgr.open_project(str(proj_a))
                mgr.open_project(str(proj_b))
                mgr.open_project(str(proj_a))
                st_a2 = mgr.wait_until_settled(timeout=25.0)
                self.assertEqual(st_a2["session"]["status"], "ready")
                self.assertEqual(st_a2["session"]["project_id"], st_a["session"]["project_id"])
                self.assertEqual(len(mgr.owned_pids()), 1)

                # Verify version compare & figure asset on Project A
                url_a2 = st_a2["session"]["live_url"].rstrip("/")
                code, payload_a2 = _http_json(f"{url_a2}/api/state")
                self.assertEqual(code, 200)
                ms_a2 = payload_a2["manuscripts"][0]
                versions = ms_a2.get("versions") or []
                if len(versions) >= 2:
                    qs = urllib.parse.urlencode(
                        {"lang": ms_a2["lang"], "from": versions[-2]["rel_path"], "to": versions[-1]["rel_path"]}
                    )
                    code, diff_resp = _http_json(f"{url_a2}/api/diff?{qs}")
                    self.assertEqual(code, 200)
                    self.assertIn("sections", diff_resp)
                figs = payload_a2.get("figures") or []
                self.assertTrue(len(figs) > 0)
                preview_url = figs[0].get("preview_url") or ""
                if preview_url.startswith("/api/asset"):
                    code, raw_img, ctype = _http_bytes(f"{url_a2}{preview_url}")
                    self.assertEqual(code, 200)
                    self.assertTrue(len(raw_img) > 100)
                    self.assertIn("image/", ctype)

                # 5. Simulate closing desktop window & reopening fresh manager instance
                mgr.shutdown()
                self.assertEqual(mgr.owned_pids(), [])

                mgr_reopen = DesktopProjectManager(state_dir=state_dir, register_atexit=False)
                try:
                    self.assertEqual(len(mgr_reopen.list_recent()), 2)
                    mgr_reopen.open_project(str(proj_a))
                    st_a3 = mgr_reopen.wait_until_settled(timeout=25.0)
                    self.assertEqual(st_a3["session"]["status"], "ready")
                    url_a3 = st_a3["session"]["live_url"].rstrip("/")

                    code, drafts_a3 = _http_json(f"{url_a3}/api/drafts")
                    self.assertEqual(code, 200)
                    self.assertEqual([d["comment_id"] for d in drafts_a3["items"]], ["draft_only_a1"])

                    code, comments_a3 = _http_json(f"{url_a3}/api/comments")
                    self.assertEqual(code, 200)
                    self.assertEqual([c["comment_id"] for c in comments_a3["comments"]], ["formal_a1"])
                finally:
                    mgr_reopen.shutdown()
                    self.assertEqual(mgr_reopen.owned_pids(), [])
            finally:
                mgr.shutdown()
                # Clean up test inbox/draft files created in user cache dir
                if inbox_a_path and inbox_a_path.exists():
                    try:
                        inbox_a_path.unlink()
                    except OSError:
                        pass
                    for cand in inbox_a_path.parent.glob(f"{inbox_a_path.name}.*.drafts.json"):
                        try:
                            cand.unlink()
                        except OSError:
                            pass

            # 6. Verify BOTH paper directories are 100% untouched (strict read-only)
            self.assertEqual(_dir_manifest(proj_a), manifest_a_before)
            self.assertEqual(_dir_manifest(proj_b), manifest_b_before)


if __name__ == "__main__":
    unittest.main()
