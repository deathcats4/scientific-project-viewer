"""Optional live handoff regression using only a disposable synthetic project."""
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from scripts.tests.test_desktop_a1 import _http_json
from desktop.manager import DesktopProjectManager


def exercise(folder, pw):
    root = folder / "paper"
    (root / "01_主稿").mkdir(parents=True)
    file = root / "01_主稿" / "manuscript_v2.md"
    original = "The sample label is DEMO-A."
    body = "# Synthetic example\n\n## 1. Test\n\n" + original + " Another label is DEMO-B.\n\nNo other changes.\n"
    body += "\n" + ("Synthetic example for the project viewer. " * 20) + "\n"
    file.with_name("manuscript_v1.md").write_text(body.replace("DEMO-A","DEMO-0"), encoding="utf8")
    file.write_text(body, encoding="utf8")
    manager = DesktopProjectManager(state_dir=folder / "state")
    try:
        manager.open_project(str(root))
        url = manager.wait_until_settled(timeout=25)["session"]["live_url"].rstrip("/")
        _, data = _http_json(url + "/api/state")
        ms = data["manuscripts"][0]
        sec = next(s for s in ms["sections"] if any(original in p["plain"] for p in s["paragraphs"]))
        comment = dict(comment_id="demo-one", file=ms["curr_rel"], content_hash=ms["content_hash"],
                       target_type="paragraph", section_id=sec["id"], section_heading=sec["heading"],
                       section_key=sec["key"], para_index=0, quote=original,
                       char_start=0, char_end=len(original), body="Correct the synthetic label DEMO-A to DEMO-C.")
        code, result = _http_json(url + "/api/comments", method="POST",
                                  headers={"Origin": url, "X-SPV-Token": data["live"]["csrf_token"]},
                                  body={"base_revision": 0, "comments": [comment]})
        assert code == 200, result
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        page.set_default_timeout(4000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: (print(d.message), d.dismiss()))
        page.goto(url)
        start = page.locator('[data-review-one="demo-one"]')
        status = page.locator("#ar-status")

        def begin():
            start.click()
            return json.loads(page.locator("#ar-request").text_content().split("\n", 1)[1])

        def receive(reply):
            page.fill("#ar-reply", json.dumps(reply))
            page.click("#ar-import")

        request = begin()
        print(request, flush=True)
        page.click("#ar-cancel")
        current = begin()
        reply = dict(task_id=request["task_id"], comment_id="demo-one", source="test", suggestion=original.replace("A.", "C."))
        receive(reply)
        expect(status).to_contain_text("不匹配")
        reply["task_id"] = current["task_id"]
        file.write_text(body.replace("DEMO-B", "DEMO-X"), encoding="utf8")
        receive(reply)
        expect(status).to_contain_text("未接收回复")
        assert page.locator("#ar-keep").is_disabled()
        page.click("#ar-cancel")
        file.write_text(body, encoding="utf8")
        page.reload()
        reply["task_id"] = begin()["task_id"]
        receive(reply)
        expect(status).to_contain_text("主稿尚未改变")
        assert page.locator("#ar-import").is_disabled()
        page.click("#ar-return")
        expect(page.locator("#ar-choice")).to_contain_text("退回")
        page.click("#ar-keep")
        expect(page.locator("#ar-choice")).to_contain_text("保留")
        assert file.read_text(encoding="utf8") == body
        revised = body.replace(original, reply["suggestion"])
        for text, outcome in [(revised.replace("DEMO-B", "DEMO-D"), "范围外"),
                              (revised.replace("No other", "More"), "范围外"),
                              (body.replace("DEMO-A", "DEMO-Z"), "不一致"),
                              (revised, "已按建议修改")]:
            file.write_text(text, encoding="utf8")
            page.click("#ar-check")
            expect(status).to_contain_text(outcome)
        (root / "outputs").mkdir()
        receipt = dict(event_type="comment_result", event_id="receipt-demo", comment_id="demo-one", resolution="applied")
        (root / "outputs/revision_ledger.jsonl").write_text(json.dumps(receipt) + "\n", encoding="utf8")
        page.click("#ar-check")
        expect(status).to_contain_text("applied")
        print(status.inner_text())
        # A different project deliberately reuses the same file, text and comment ID.
        other = folder / "other"
        target = other / ms["curr_rel"]
        target.parent.mkdir(parents=True)
        target.write_text(body, encoding="utf8")
        target.with_name("manuscript_v1.md").write_text(body.replace("DEMO-A","DEMO-0"), encoding="utf8")
        manager.open_project(str(other))
        url = manager.wait_until_settled(timeout=25)["session"]["live_url"].rstrip("/")
        _, other_data = _http_json(url + "/api/state")
        assert other_data["project_id"] != data["project_id"]
        code, _ = _http_json(url + "/api/comments", method="POST",
                             headers={"Origin": url, "X-SPV-Token": other_data["live"]["csrf_token"]},
                             body={"base_revision": 0, "comments": [comment]})
        assert code == 200
        page.goto(url)
        begin()
        receive(reply)
        expect(status).to_contain_text("不匹配")
        assert page.locator("#ar-keep").is_disabled()
        assert not errors, errors
        browser.close()
    finally:
        manager.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), sync_playwright() as playwright:
        exercise(Path(tmp), playwright)
