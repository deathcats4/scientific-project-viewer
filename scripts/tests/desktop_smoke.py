"""Optional desktop smoke test. Run from the repository root with Edge and Playwright."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import urllib.request
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from scripts.tests.test_desktop_a1 import FIXTURE_DIR, _dir_manifest, _http_json
from desktop.manager import DesktopProjectManager
from desktop.server import create_desktop_server


def smoke(tmp, pw):
    a, b = [shutil.copytree(FIXTURE_DIR, tmp / name / "same paper") for name in ("A", "B")]
    ledger = a / "outputs/revision_ledger.jsonl"
    with ledger.open("a", encoding="utf8") as out:
        for i, status in enumerate(("applied", "rejected", "partial", "needs_confirm")):
            out.write("\n" + json.dumps(dict(event_type="comment_result", event_id=f"result{i}",
                                        comment_id=f"test{i}", resolution=status)) + "\n")
    before = [_dir_manifest(path) for path in (a, b)]
    manager = DesktopProjectManager(state_dir=tmp / "state")
    server, _ = create_desktop_server(manager)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        manager.open_project(str(a))
        url = manager.wait_until_settled(timeout=25)["session"]["live_url"].rstrip("/")
        with urllib.request.urlopen(url, timeout=10) as response:
            assert response.headers["Content-Security-Policy"] == "frame-ancestors " + manager.desktop_origin
        _, data = _http_json(url + "/api/state")
        assert data["live"]["desktop_origin"] == manager.desktop_origin
        assert data["comment_results"]["test0"]["resolution"] == "applied"
        comments = []
        for i in range(39):
            ms = data["manuscripts"][i % 2]
            sec = next(s for s in ms["sections"] if any(p.get("target_idx") == 0 for p in s["paragraphs"]))
            comments.append(dict(comment_id=f"test{i}", file=ms["curr_rel"], target_type="paragraph",
                                 section_id=sec["id"], section_heading=sec["heading"], section_key=sec["key"],
                                 para_index=0, content_hash=ms["content_hash"], body=f"note-{i:02}"))
        comments[4]["file"] = "old.md"
        comments[5]["content_hash"] = "a" * 64
        code, result = _http_json(url + "/api/comments", method="POST",
                                  headers={"Origin": url, "X-SPV-Token": data["live"]["csrf_token"]},
                                  body={"base_revision": 0, "comments": comments})
        assert code == 200, result
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 920})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(manager.desktop_origin)
        frame = page.frame_locator("#workbench-frame")
        badge = page.locator("#inbox-badge")
        total = 37 + len(data["decisions"])
        expect(badge).to_have_text(str(total), timeout=12000)
        page.click("#btn-inbox")
        items = page.locator(".inbox-item")
        expect(items).to_have_count(total)
        for i, label in enumerate(["部分执行", "待确认", "旧版批注", "位置待核对"], 2):
            expect(items.filter(has_text=f"note-{i:02}")).to_contain_text(label)
        page.click('[data-inbox-filter="comment"]')
        expect(items).to_have_count(35)
        for i in (37, 38):
            items.filter(has_text=f"note-{i}").click()
            expect(frame.locator('#inspector-scroll [data-focus-cmt-id="test%d"]' % i)).to_be_in_viewport()
            if i == 37:
                page.click("#btn-inbox")
        print("Inbox counts, receipts, cross-manuscript navigation OK")
        draft = frame.locator("#cmt-input")
        draft.fill("only-in-project-A")
        expect(badge).to_have_text(str(total + 1))

        def reopen(path):
            page.click("#btn-close-project", timeout=5000)
            page.fill("#welcome-path-input", str(path), timeout=5000)
            page.press("#welcome-path-input", "Enter")
            expect(draft).to_be_visible(timeout=12000)

        reopen(b)
        expect(draft).to_have_value("")
        expect(frame.locator("#cnt-cmt")).to_have_text("0")
        expect(badge).to_have_text(str(len(data["decisions"])))
        reopen(a)
        expect(badge).to_have_text(str(total + 1))
        page.click("#btn-inbox")
        page.click('[data-inbox-filter="draft"]')
        items.filter(has_text="only-in-project-A").click()
        expect(draft).to_have_value("only-in-project-A")
        frame.locator('[data-lang="en"]').first.click(timeout=3500)
        base = frame.locator("#sel-compare-base")
        base.select_option(index=1, timeout=4000)
        assert base.input_value() != "default"
        base.select_option("default")
        page.click('[data-nav-view="figures"]')
        expect(frame.locator("#view-figures img").first).to_be_visible()
        page.context.set_offline(True)
        page.click('[data-nav-view="review"]')
        expect(draft).to_have_value("only-in-project-A")
        page.context.set_offline(False)
        frame.locator("#btn-open-export").click()
        with page.expect_download(timeout=5000) as download:
            frame.locator("#btn-download-json").click()
        exported = json.loads(download.value.path().read_text(encoding="utf-8-sig"))
        assert "only-in-project-A" not in str(exported)
        assert {c["comment_id"] for c in exported["comments"]} == {f"test{i}" for i in range(39) if i not in (0, 1, 3, 4)}
        print("Project isolation, draft recovery, version switch, figure, offline reading, export OK")
        browser.close()
        assert not errors, errors
        assert before == [_dir_manifest(path) for path in (a, b)]
    finally:
        manager.shutdown()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder), sync_playwright() as playwright:
        smoke(Path(folder), playwright)
