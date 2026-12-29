import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from learning import Library
import venue_format as vf
import live_server as ls
import scan_project as sp


class LearningTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        home = Path(td.name)
        mocked = patch.object(Path, "home", return_value=home)
        mocked.start()
        self.addCleanup(mocked.stop)
        for name in ("one", "two"):
            (home / name).mkdir()
        self.a, self.b = Library(home / "one"), Library(home / "two")
        self.row = dict(rule="Use an external key", context="scatterplots", category="图件",
                        status="candidate", source="example source")

    def test_scope_history_and_retirement(self):
        a, b = self.a, self.b
        a.set_capture(True)
        self.assertTrue(a.read()["capture"])
        self.assertFalse(b.read()["capture"])
        row = a.save(self.row)
        self.assertEqual([], b.read()["cards"])
        with self.assertRaises(ValueError):
            a.save(dict(row, status="personal"))
        new = a.save(dict(row, status="personal", rule="Use an unboxed key", confirm=True))
        self.assertEqual(len(new["history"]), 1)
        shared = b.read()["cards"][0]
        self.assertNotIn("example source", str(shared))
        self.assertNotIn("external key", str(shared))
        with self.assertRaises(ValueError):
            b.save(dict(shared, status="retired"))
        with self.assertRaises(FileExistsError):
            a.save(row)
        a.save(dict(new, status="retired"))
        self.assertFalse(b.read()["cards"])
        self.assertEqual([], list(a.root.iterdir()))
        a.set_capture(False)
        self.assertFalse(a.read()["capture"])

    def test_automatic_modes_are_scoped_and_reversible(self):
        a, b = self.a, self.b
        self.assertTrue(a.set_adaptive(True)["capture"])
        self.assertTrue(a.read()["adaptive"])
        row = a.save(dict(self.row, status="learned"))
        with self.assertRaises(ValueError):
            a.save(dict(self.row, status="observed"))
        a.save(dict(self.row, category="文风", status="observed"))
        self.assertFalse(b.read()["cards"])
        a.save(dict(row, status="retired"))
        a.set_capture(False)
        a.set_capture(True)
        self.assertFalse(a.read()["adaptive"])
        self.assertEqual({c["status"] for c in a.read()["cards"]}, {"observed", "retired"})

    def test_evidence_and_read_only(self):
        root = self.a.root
        (root / "LAYOUT-PROFILE.md").write_text(
            "| outside |\n<!-- LAYOUT-NOTES:START -->\n| a | b | c | d | e |\n<!-- LAYOUT-NOTES:END -->")
        (root / ".manuscript_lint.baseline.json").write_text(json.dumps({
            "sections":{"Results":{"sources":[{"path":"private/example.pdf", "share_percent":100}]}}}))
        data = self.a.read()
        self.assertEqual(data["notes"], [["a", "b", "c", "d", "e"]])
        self.assertEqual(data["sections"][0]["samples"][0]["name"], "example.pdf")
        self.assertFalse(self.a.folder.exists())
        with self.assertRaises(ValueError):
            Library(Path.home()).save(self.row)
        with self.assertRaises(ValueError):
            self.a.save(dict(self.row, id="../outside"))

    def make_profile(self):
        root = self.a.root
        guide = root / "sample.pdf"
        proof = root / "output.pdf"
        draft = root / "manuscript_v01.md"
        guide.write_bytes(b"source")
        proof.write_bytes(b"output")
        if not draft.exists():
            draft.write_bytes(b"draft")
        profile = root / "VENUE-FORMAT.md"
        profile.write_text("\n".join([
            vf.START, "- 期刊：Example", "- 版本：2025", "- 范围：Revision", "- 核对稿：R1",
            f"- 指南：sample.pdf {vf.digest(guide)}", f"- 成品：output.pdf {vf.digest(proof)}",
            f"- 主稿：manuscript_v01.md {vf.digest(draft)}",
            "| Title | 2@10-33,1 · A | private-rule | decision | actual | 已核对 | 5 |",
            vf.END]), encoding="utf8")
        return profile, guide, proof, draft

    def test_guide_before_drafting(self):
        root = self.a.root
        guide = root / "sample.pdf"
        guide.write_bytes(b"source")
        profile = root / "VENUE-FORMAT.md"
        profile.write_text("\n".join([
            vf.START, "- 期刊：Example", "- 版本：2025", "- 范围：Submission",
            f"- 指南：sample.pdf {vf.digest(guide)}", "### Front matter",
            "| 项目 | 出处 | 期刊要求 |", "| --- | --- | --- |",
            "| Title | 2 · A | Sentence case |", "### Tables",
            "| Caption | 3 | Above |", vf.END]), encoding="utf8")
        for only in (True, False):
            v = vf.read_venue(root, guide_only=only)
            self.assertEqual(v["warnings"], [])
            self.assertFalse(v["comparison"])
            self.assertEqual([r["group"] for r in v["rows"]], ["Front matter", "Tables"])
            self.assertEqual(v["rows"][0]["rule"], "Sentence case")
        self.assertEqual(sp.analyze_project(root)["active_list"], [])

    def test_web_and_text_sources_need_no_pdf(self):
        self.assertEqual(vf.reference("2025 年官网公告 · 第 3 条")[2], "-")
        self.assertEqual(vf.reference("2025-01-01 · 文字说明")[2], "-")
        root = self.a.root
        profile = root / "VENUE-FORMAT.md"
        profile.write_text("\n".join([
            vf.START, "- 期刊：Example", "- 版本：2025", "- 范围：Submission",
            "| Word limit | https://example.org/a?x=1&y=2#abs · Abstract · 2025-01-01 | 100 words |",
            "| Title | 样刊 · 图3 | 只作参考 |", "| Other | - | 待核 |",
            "| Note | javascript:alert(1) | Text preserved |",
            "| More | https://user:pass@example.org | Check |", vf.END]), encoding="utf8")
        for only in (True, False):
            v = vf.read_venue(root, guide_only=only)
            self.assertEqual(v["warnings"], [])
            self.assertEqual(v["files"], {})
            web, sample, other, bad, auth = v["rows"]
            self.assertEqual(web["guide"], [])
            self.assertEqual(web["url"], "https://example.org/a?x=1&y=2#abs")
            self.assertIn("2025-01-01", web["ref"])
            self.assertEqual(sample["ref"], "样刊 · 图3")
            self.assertEqual(other["ref"], "出处待核")
            self.assertFalse(bad["url"] or auth["url"])
            self.assertEqual(bad["rule"], "Text preserved")

    def test_web_comparison_and_mixed_sources(self):
        root = self.a.root
        profile, guide, proof, draft = self.make_profile()
        original = profile.read_text(encoding="utf8")
        url = "https://example.org/instructions"
        mixed = original.replace(vf.END, f"| Other | {url} | Web rule |\n"+vf.END)
        profile.write_text(mixed, encoding="utf8")
        self.assertEqual(vf.read_venue(root)["rows"][1]["url"], url)
        profile.write_text(original.replace("2@10-33,1 · A", url).replace(
            f"- 指南：sample.pdf {vf.digest(guide)}", ""), encoding="utf8")
        v = vf.read_venue(root)
        self.assertEqual(v["warnings"], [])
        self.assertEqual(v["rows"][0]["proof"], [5])
        self.assertTrue(v["comparison"])

    def test_format_scope_and_stale_records(self):
        root = self.a.root
        self.assertIsNone(vf.read_venue(root))
        profile, guide, proof, draft = self.make_profile()
        result = vf.read_venue(root)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["rows"][0]["bands"], {"guide2": [10, 33]})
        self.assertEqual(result["rows"][0]["guide"], [2, 1])
        self.assertIsNone(vf.read_venue(self.b.root))
        original = profile.read_text(encoding="utf8")
        for bad in ("2@85-12", "../1", "0", "3@20-105"):
            profile.write_text(original.replace("2@10-33", bad), encoding="utf8")
            self.assertIn("error", vf.read_venue(root))
        (root.parent / "sample.pdf").write_bytes(guide.read_bytes())
        profile.write_text(original.replace("sample.pdf", "../sample.pdf"), encoding="utf8")
        self.assertFalse(vf.read_venue(root)["files"]["guide"]["ok"])
        profile.write_text(original, encoding="utf8")
        proof.write_bytes(b"re-export")
        draft.unlink()
        self.assertEqual(len(vf.read_venue(root)["warnings"]), 2)

    def test_live_api_auth_keepalive_and_html_isolation(self):
        root = self.a.root
        (root / "manuscript_v01.md").write_text("# Draft\n\n## Discussion\n\n" + "Sample text. " * 160, encoding="utf-8")
        (root / "LAYOUT-PROFILE.md").write_text(
            "<!-- LAYOUT-NOTES:START -->\n| 轴线 | 示例第 1 页 | 显示主刻度 | 定量图 | 检查刻度方向 |\n<!-- LAYOUT-NOTES:END -->",
            encoding="utf-8",
        )
        (root / "AUTHOR-VOICE.md").write_text("# Author Voice\n", encoding="utf-8")
        (root / ".manuscript_lint.baseline.json").write_text(
            json.dumps({"sections": {"Abstract": {"extractor": "section-scope-2", "sources": [{"path": "demo.pdf", "en_words": 200, "sentences": 8, "share_percent": 100, "zh_chars": 0}]}}}),
            encoding="utf-8",
        )
        _, guide, proof, draft = self.make_profile()
        sha = vf.digest(guide)
        cache = vf.cache_dir(root, sha)
        cache.mkdir(parents=True)
        sample = b"\xff\xd8\xffTEST\xff\xd9"
        for n in (2, 9):
            (cache / f"{n}.jpg").write_bytes(sample)
        inbox = Path.home() / "inbox.json"
        inbox.write_text(json.dumps({"revision": 1, "comments": [{"comment_id": "c-1", "target_type": "document", "body": "图例不要边框"}]}), encoding="utf-8")
        tpl = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"
        state = ls.LiveWorkbenchState(root, inbox, sp.SKIP_DIRS, sp.analyze_project, sp.build_workbench_payload, tpl)
        server = ls.create_live_server(state, port=0)
        th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        th.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            def req(method: str, path: str, body: dict | None = None, headers: dict | None = None):
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    raw = json.dumps(body).encode("utf-8") if body is not None else None
                    hdrs = {"Content-Type": "application/json"} if raw is not None else {}
                    if headers:
                        hdrs.update(headers)
                    conn.request(method, path, body=raw, headers=hdrs)
                    resp = conn.getresponse()
                    data = resp.read()
                    return resp.status, dict(resp.getheaders()), data
                finally:
                    conn.close()

            status, _, raw = req("GET", "/api/learning")
            self.assertEqual(status, 200)
            payload = json.loads(raw.decode("utf-8"))
            self.assertFalse(payload["capture"])
            self.assertEqual(len(payload["notes"]), 1)
            self.assertEqual(payload["sections"][0]["samples"][0]["name"], "demo.pdf")
            self.assertEqual(payload["venueFormat"]["warnings"], [])
            guide_view = json.loads(req("GET", "/api/venue")[2])
            self.assertTrue(guide_view["comparison"])
            self.assertEqual(set(guide_view["files"]), {"guide"})
            self.assertEqual(guide_view["rows"][0]["rule"], "private-rule")
            self.assertNotIn("actual", str(guide_view))
            self.assertNotIn("output.pdf", str(guide_view))
            url = "/api/venue-page/guide/" + sha + "/"
            access = {"X-SPV-Token": state.csrf_token}
            (root / "TASK_MANAGER.md").write_text("## 阻塞项\n- private-overview", encoding="utf-8")
            self.assertEqual(req("GET", "/api/overview")[0], 403)
            self.assertEqual(req("GET", "/api/research")[0], 403)
            study = json.loads(req("GET", "/api/research", headers=access)[2])
            self.assertEqual(study["records"]["next"][0]["body"], "private-overview")
            self.assertEqual(json.loads(req("GET", "/api/overview", headers=access)[2])["next"][0]["body"], "private-overview")
            self.assertEqual(req("GET", url + "2")[0], 403)
            self.assertEqual(req("GET", url + "2", headers=access)[2], sample)
            for page in ("9", "../2", "2.jpg"):
                self.assertEqual(req("GET", url + page, headers=access)[0], 404)
            guide.write_bytes(b"other")
            self.assertEqual(req("GET", url + "2", headers=access)[0], 404)
            self.assertTrue(json.loads(req("GET", "/api/learning")[2])["venueFormat"]["warnings"])

            # Early 403 rejection must close the connection so follow-up POSTs never see leftover body bytes
            status1, hdrs1, _ = req("POST", "/api/learning", {"capture": True}, {"Origin": origin})
            self.assertEqual(status1, 403)
            self.assertEqual(hdrs1.get("Connection", "").lower(), "close")
            status2, hdrs2, _ = req("POST", "/api/learning", {"capture": True})
            self.assertEqual(status2, 403)
            self.assertEqual(hdrs2.get("Connection", "").lower(), "close")

            auth = {"Origin": origin, "X-SPV-Token": state.csrf_token}
            self.assertEqual(req("GET", "/api/academic")[0], 403)
            self.assertEqual(req("POST", "/api/academic", {"enabled": True})[0], 403)
            self.assertFalse(json.loads(req("GET", "/api/academic", headers=access)[2])["enabled"])
            self.assertEqual(req("POST", "/api/academic", {"enabled": "yes"}, auth)[0], 400)
            self.assertTrue(json.loads(req("POST", "/api/academic", {"enabled": True}, auth)[2])["enabled"])
            self.assertTrue(json.loads(req("POST", "/api/academic", {"task": "盲写引言"}, auth)[2])["limited"])
            self.assertEqual(json.loads(req("GET", "/api/academic", headers=access)[2])["runs"], [])
            status, _, raw = req("POST", "/api/learning", {"capture": True}, auth)
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(raw.decode("utf-8"))["capture"])
            self.assertTrue(json.loads(req("POST", "/api/learning", {"adaptive": True}, auth)[2])["adaptive"])
            self.assertTrue(json.loads(req("GET", "/api/learning")[2])["adaptive"])
            self.assertFalse(self.b.read()["capture"])

            secret_rule = "讨论保留影响判断的关键数值"
            status, _, raw = req(
                "POST",
                "/api/learning",
                {"rule": secret_rule, "context": "讨论段", "category": "文风", "status": "personal", "source": "批注 · c-1", "confirm": False},
                auth,
            )
            self.assertEqual(status, 400)
            status, _, raw = req(
                "POST",
                "/api/learning",
                {"rule": secret_rule, "context": "讨论段", "category": "文风", "status": "personal", "source": "批注 · c-1", "confirm": True},
                auth,
            )
            self.assertEqual(status, 200)
            saved = json.loads(raw.decode("utf-8"))
            self.assertEqual(saved["revision"], 1)

            # Stale revision triggers 409
            status, _, _ = req(
                "POST",
                "/api/learning",
                {"id": saved["id"], "revision": 0, "rule": secret_rule, "context": "讨论段", "category": "文风", "status": "retired", "source": "批注 · c-1"},
                auth,
            )
            self.assertEqual(status, 409)

            # Live page injects learning module; offline & share HTML omit personal rules and learning module
            status, _, live_html = req("GET", "/")
            self.assertEqual(status, 200)
            self.assertIn("data-view=\"learning\"", live_html.decode("utf-8"))
            self.assertIn("data-view=\"venue\"", live_html.decode("utf-8"))
            self.assertIn('data-view="overview"', live_html.decode("utf-8"))
            self.assertIn('data-view="research"', live_html.decode("utf-8"))
            self.assertNotIn(b"private-overview", live_html)
            model = sp.analyze_project(root)
            offline_html = sp.render_html_document(model, share_mode=False)
            share_html = sp.render_html_document(model, share_mode=True)
            for html_doc in (offline_html, share_html):
                self.assertNotIn(secret_rule, html_doc)
                self.assertNotIn("data-view=\"learning\"", html_doc)
                self.assertNotIn("private-rule", html_doc)
                self.assertNotIn("data-view=\"venue\"", html_doc)
                self.assertNotIn('data-view="overview"', html_doc)
                self.assertNotIn('data-view="research"', html_doc)
                self.assertNotIn("private-overview", html_doc)
            guide.write_bytes(b"source")
            (root / "manuscript_v02.md").write_bytes(draft.read_bytes()+b" Updated.")
            state.get_snapshot(force=True)
            self.assertIn("当前主稿与核对稿不同", json.loads(req("GET", "/api/learning")[2])["venueFormat"]["warnings"])

            # Profile files are not misclassified as manuscripts and inbox stays untouched
            ms_names = {m.get("rel_path", "") for m in model.get("manuscripts", [])}
            self.assertNotIn("LAYOUT-PROFILE.md", ms_names)
            self.assertNotIn("AUTHOR-VOICE.md", ms_names)
            self.assertEqual(len(state.read_comments()[1]["comments"]), 1)
        finally:
            server.shutdown()
            server.server_close()
