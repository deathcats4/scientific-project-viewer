"""Synthetic Word projects only. No Word installation or third-party packages."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scan_project as sp


def write_word(path, lines, stamp, extra="", media=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in lines)
    if media:
        body += ('<w:p><a:blip r:embed="pic"/></w:p><w:p><w:r><w:t>图 1 示例</w:t></w:r></w:p>'
                 '<w:p><a:blip r:embed="link"/></w:p><w:p><w:r><w:t>图 2 外链</w:t></w:r></w:p>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml",
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                   'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   f'<w:body>{body}</w:body></w:document>')
        z.writestr("extra.txt", extra)
        if media:
            z.writestr("word/_rels/document.xml.rels",
                       '<Relationships><Relationship Id="pic" Target="media/image1.png" Type="http://example/image"/>'
                       '<Relationship Id="link" TargetMode="External" Target="https://example.org/x" '
                       'Type="http://example/image"/></Relationships>')
            z.writestr("word/media/image1.png", b"\x89PNG\r\n\x1a\nsynthetic")
    os.utime(path, (stamp, stamp))


def paper(topic="forest"):
    return ["Observations in experimental plots", "Abstract", "1 Introduction",
            *[f"Measurements of {topic} in experimental plot {i} show {i*9} units of {topic} "
              f"on day {i*3}. We repeated {topic} observations in sector {i*5}." for i in range(48)],
            "Conclusions", "Reference", "Identical references. " * 250]


class WordDiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.root = self.out / "input"
        t = 1700000000
        for name, n in (("old/report_v98.docx", 1), ("a/text.docx", 2), ("b/text.docx", 3)):
            write_word(self.root / name, paper() + [str(n)], t + n)
        write_word(self.root / "clean.docx", paper() + ["3"], t + 4, "format only", media=True)
        shutil.copyfile(self.root / "a/text.docx", self.root / "duplicate.docx")
        write_word(self.root / "response_to_reviewers.docx", paper(), t + 5)
        write_word(self.root / "~$lock.docx", paper(), t + 6)
        write_word(self.root / "other/text.docx",
                   paper()[:3] + [f"Rainfall declined near beach site {i} in spring. " * 4 for i in range(40)]
                   + paper()[-3:], t + 7)
        (self.root / "zotero_extracts").mkdir()
        (self.root / "zotero_extracts" / "article.txt").write_text("\n".join(paper()) * 7)
        (self.root / "正文重构路线.md").write_text("这是我的写作笔记。" * 60, encoding="utf-8")

    def test_discovery_without_ledger(self):
        model = sp.analyze_project(self.root)
        self.assertEqual([e.rel_path for e in model["active_list"]], ["clean.docx"])
        versions = model["all_versions_by_lang"]["en"]
        self.assertEqual([e.rel_path for e in versions],
                         ["clean.docx", "b/text.docx", "a/text.docx", "old/report_v98.docx"])
        self.assertFalse(model["archives"])
        idx = sp.serialize_summary(model)["word_index"]
        self.assertEqual(sp.serialize_summary(model)["timeline_count"], 4)
        self.assertEqual(idx["languages"]["en"]["versions"][2]["aliases"], ["duplicate.docx"])
        self.assertIn("other/text.docx", str(idx["alternatives"]))
        live = sp.build_workbench_payload(model, live_asset_mode=True)
        self.assertEqual(len(live["timeline"]), 4)
        self.assertEqual(live["timeline"][1]["comparison"]["from_rel"], "a/text.docx")
        self.assertEqual(live["timeline"][1]["comparison"]["to_rel"], "b/text.docx")
        self.assertEqual(live["timeline"][0]["comparison"]["to_rel"], "clean.docx")
        self.assertNotIn("duplicate.docx", json.dumps(sp.build_workbench_payload(model, share_mode=True)))
        self.assertFalse(sp.compute_arbitrary_diff_payload(model, "en", "a/text.docx", "clean.docx")["is_readonly"])
        self.assertTrue(sp.compute_arbitrary_diff_payload(model, "en", "a/text.docx", "b/text.docx")["is_readonly"])

    def test_explicit_alias_and_baseline_precede_inference(self):
        model = sp.analyze_project(self.root, "duplicate.docx", "other/text.docx")
        self.assertEqual(model["diffs"][0].curr_rel, "duplicate.docx")
        self.assertEqual(model["diffs"][0].prev_rel, "other/text.docx")
        self.assertNotIn("a/text.docx", [e.rel_path for e in model["all_versions_by_lang"]["en"]])

    def test_quick_index_is_private_and_contains_no_prose(self):
        jp = self.out / "index.json"
        args = ["--root", str(self.root), "--index-only", "--json", str(jp)]
        self.assertEqual(sp.main(args), 0)
        index = json.loads(jp.read_text(encoding="utf-8"))
        self.assertEqual(index["schema"], "scientific-project-viewer.index.v1")
        self.assertIn("clean.docx", jp.read_text(encoding="utf-8"))
        self.assertNotIn("Measurements of", jp.read_text(encoding="utf-8"))
        self.assertEqual(sp.main(args + ["--share"]), 2)
        self.assertEqual(sp.main(args[:-1] + [str(self.root / "index.json")]), 2)
        self.assertFalse((self.root / "index.json").exists())

    def test_snapshot_distinguishes_copies_and_overwrites(self):
        args = ["--root", str(self.root), "--index-only", "--json"]
        old = self.out / "before.json"
        new = self.out / "after.json"
        self.assertEqual(sp.main(args + [str(old)]), 0)
        saved = old.read_bytes()
        (self.root / "b/text.docx").rename(self.root / "moved.docx")
        write_word(self.root / "clean.docx", paper() + ["edited"], 1700000100)
        write_word(self.root / "next.docx", paper() + ["new"], 1700000200)
        self.assertEqual(sp.main(args + [str(new), "--since-index", str(old)]), 0)
        delta = json.loads(new.read_text(encoding="utf-8"))["changes"]
        self.assertEqual(delta, dict(new_files=["next.docx"], changed_in_place=["clean.docx"],
                                     new_paths_with_known_content=["moved.docx"], no_longer_selected=["b/text.docx"]))
        self.assertEqual(sp.main(args + [str(old), "--since-index", str(old)]), 2)
        self.assertEqual(old.read_bytes(), saved)
        other = self.out / "other"
        other.mkdir()
        self.assertEqual(sp.main(["--root", str(other), "--index-only", "--json", str(new),
                                  "--since-index", str(old)]), 2)

    def test_unrelated_language_and_existing_index(self):
        unrelated = self.root / "other" / "论文初稿.docx"
        write_word(unrelated, ["题名", "摘要", "引言", "很多样品的类型与地区有关系。" * 80, "结论"], 1700000050)
        model = sp.analyze_project(self.root)
        self.assertEqual(list(model["all_versions_by_lang"]), ["en"])
        self.assertIn("other/论文初稿.docx", str(model["word_index"]["alternatives"]))
        out = self.root / "outputs"
        out.mkdir()
        (out / "INDEX.md").write_text(
            "## 主稿入口\n- 主稿：`a/text.docx`\n- 中文主稿：`other/论文初稿.docx`\n", encoding="utf-8")
        model = sp.analyze_project(self.root)
        self.assertEqual({e.rel_path for e in model["active_list"]}, {"a/text.docx", "other/论文初稿.docx"})
        self.assertEqual(model["debug"]["scores"]["en"]["source"], "index")

    def test_pinned_middle_draft_and_time_order(self):
        model = sp.analyze_project(self.root, "b/text.docx")
        self.assertEqual(model["diffs"][0].prev_rel, "a/text.docx")
        self.assertIn("clean.docx", [e.rel_path for e in model["all_versions_by_lang"]["en"]])
        write_word(self.root / "early_2021.2.3.docx", paper() + ["dated"], 1800000000)
        model = sp.analyze_project(self.root)
        self.assertEqual(model["diffs"][0].curr_rel, "clean.docx")
        record = model["word_index"]["languages"]["en"]["versions"][-1]
        self.assertEqual(record["date"], "2021-02-03")
        self.assertEqual(record["date_source"], "文件名日期")

    def test_weak_evidence_and_unreadable_files_are_not_versions(self):
        (self.root / "bad.docx").write_bytes(b"broken")
        write_word(self.root / "loose.docx", ["Table 1 Samples"] + paper()[3:-3], 1700000060)
        write_word(self.root / "last.docx", ["Dear Editor,"] + paper(), 1700000070)
        model = sp.analyze_project(self.root)
        self.assertEqual(len(model["all_versions_by_lang"]["en"]), 4)
        self.assertEqual(model["word_index"]["unreadable"], ["bad.docx"])
        self.assertEqual(model["diffs"][0].curr_rel, "clean.docx")
        self.assertNotIn("bad.docx", sp.render_html_document(model, share_mode=True))

    def test_titles_tables_and_embedded_images(self):
        model = sp.analyze_project(self.root)
        self.assertEqual([f.label for f in model["figures"]], ["Fig. 1"])
        self.assertIn("data:image/png", model["figures"][0].full_src)
        self.assertIn("## Reference", sp.extract_docx_text_safe(self.root / "clean.docx"))
        secs = sp.compute_document_sections("## 3.1 实验\nA\n## 4.结果\nB\n## 参考文献\nC",
                                            "## 4 结果\nB\n## Reference\nC")
        self.assertEqual(secs[1].prev_heading, "4.结果")
        self.assertEqual(secs[2].prev_heading, "参考文献")
        self.assertEqual(sum(x.added_units for x in secs), 0)
        table = "| ID | Value |\n| --- | --- |\n| A | 3-5 |\n| B | 5-7 |"
        p = sp.diff_paragraph_pair(table, table.replace("3-5", "3~5"))[0]
        self.assertEqual((p.added_units, p.deleted_units), (1, 1))
        self.assertIn("<del", p.html_content)
        self.assertNotIn("<del", p.clean_html)
        self.assertNotIn("<del", sp.diff_paragraph_pair(table, table + "\n| C | 7 |")[0].html_content)

    def test_workbench_embeds_one_copy_of_each_word_figure(self):
        model = sp.analyze_project(self.root)
        source = model["figures"][0].full_src
        self.assertTrue(source.startswith("data:image/png;base64,"))
        self.assertEqual(model["figures"][0].thumb_src, source)

        for mode in ({}, {"share_mode": True}, {"live_asset_mode": True}):
            with self.subTest(mode=mode):
                figure = sp.build_workbench_payload(model, **mode)["figures"][0]
                self.assertTrue(figure["previewable"])
                self.assertEqual(figure["full_src"], source)
                self.assertEqual(figure["thumb_src"], "")

        self.assertEqual(sp.render_html_document(model).count(source), 1)

    def test_workbench_dedup_versions_and_keeps_distinct_thumbnails(self):
        model = sp.analyze_project(self.root)
        fig = model["figures"][0]
        same_uri = fig.full_src
        small_uri = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgc="
        big_uri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAADklEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        fig.versions = [
            sp.FigureVersion(
                id="v1", label="v1", date="2026-12-01", size="1 KB",
                rel_path="figs/_history/Fig1/v1.png", abs_path=None,
                thumb_src=same_uri, full_src=same_uri,
            ),
            sp.FigureVersion(
                id="v2", label="v2", date="2026-12-02", size="2 KB",
                rel_path="figs/_history/Fig1/v2.png", abs_path=None,
                thumb_src=small_uri, full_src=big_uri,
            ),
        ]
        # Distinct thumb vs full on a separate figure should both stay intact
        distinct_fig = sp.FigureItem(
            label="Fig. 2", sort_key=(0, 2, ""), rel_path="figs/Fig2.png",
            abs_path=None, size=2048, mtime=fig.mtime, previewable=True,
            format_tag="PNG", thumb_src=small_uri, full_src=big_uri,
            versions=[], embedded=True,
        )
        model["figures"].append(distinct_fig)

        payload = sp.build_workbench_payload(model)
        f0 = payload["figures"][0]
        self.assertEqual(f0["versions"][0]["thumb_src"], "")
        self.assertEqual(f0["versions"][0]["full_src"], same_uri)
        self.assertEqual(f0["versions"][1]["thumb_src"], small_uri)
        self.assertEqual(f0["versions"][1]["full_src"], big_uri)

        f1 = payload["figures"][1]
        self.assertEqual(f1["thumb_src"], small_uri)
        self.assertEqual(f1["full_src"], big_uri)

    def test_scientific_docx_structure_in_reader_and_version_comparisons(self):
        def run(text, script=""):
            props = f'<w:rPr><w:vertAlign w:val="{script}"/></w:rPr>' if script else ""
            return f"<w:r>{props}<w:t>{escape(text)}</w:t></w:r>"

        def paragraph(*runs):
            return f"<w:p>{''.join(runs)}</w:p>"

        def math_run(text):
            return f"<m:r><m:t>{escape(text)}</m:t></m:r>"

        left, right = math_run("a"), math_run("b")
        fraction = f"<m:f><m:num>{left}</m:num><m:den>{right}</m:den></m:f>"
        subscript = f"<m:sSub><m:e>{left}</m:e><m:sub>{right}</m:sub></m:sSub>"

        def formula(body):
            return f"<m:oMath>{body}</m:oMath>"

        def table(chemical):
            def row(*cells):
                return "<w:tr>" + "".join(f"<w:tc>{paragraph(cell)}</w:tc>" for cell in cells) + "</w:tr>"

            return f"<w:tbl>{row(run('Sample'), run('Oxide'))}{row(run('A'), chemical)}</w:tbl>"

        def write_raw_word(name, body):
            path = self.root / name
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml",
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
                    f"<w:body>{body}</w:body></w:document>")
            return path

        prose = "A synthetic calibration in the analysis gives 4.9×10"
        old_runs = (run(prose), run("−4"), run(" in this measurement. The expression is "), formula(fraction))
        new_runs = (run(prose), run("−", "superscript"), run("4", "superscript"),
                    run(" in this measurement. The expression is "), formula(subscript))
        revisions = paragraph(f"<w:moveFrom>{run('Old place')}</w:moveFrom>",
            f"<w:moveTo>{run('New place')}</w:moveTo>", run(" with formula "),
            formula(f"<w:del>{math_run('dropped')}</w:del><w:ins>{math_run('kept')}</w:ins>"))
        standalone = f"<m:oMathPara>{formula(fraction)}</m:oMathPara>"
        unsupported = paragraph(run("Complex: "), formula('<m:rad><m:deg>' + math_run("3") +
                               f"</m:deg><m:e>{left}</m:e></m:rad>"))
        literal_dollar = paragraph(run("Cost $5 for the reference. Formula: "), formula(fraction))
        old = write_raw_word("symbols_v1.docx", paragraph(*old_runs) + table(run("UO2")))
        new = write_raw_word("symbols_v2.docx", paragraph(*new_runs) +
                             table(run("UO") + run("2", "subscript")) + revisions +
                             standalone + unsupported + literal_dollar)

        extracted = sp.extract_docx_text_safe(new)
        self.assertIn("4.9×10^{−4}", extracted)
        self.assertIn("$a_{b}$", extracted)
        self.assertIn("UO_{2}", extracted)
        self.assertIn("New place with formula $kept$", extracted)
        self.assertNotIn("Old place", extracted)
        self.assertNotIn("dropped", extracted)
        self.assertIn(r"$$\dfrac{a}{b}$$", extracted)

        model = sp.analyze_project(self.root, manuscript_override=new.name, baseline_override=old.name)
        for sharing in (False, True):
            payload = sp.build_workbench_payload(model, share_mode=sharing)
            manuscript = next(item for item in payload["manuscripts"] if "4.9×10" in json.dumps(item, ensure_ascii=False))
            paragraphs = [p for sec in manuscript["sections"] for p in sec["paragraphs"]]
            prose_change = next(p for p in paragraphs if prose in p["plain"])
            self.assertIn("<sup>−4</sup>", prose_change["clean_html"])
            self.assertIn("<sup>−4</sup>", prose_change["diff_html"])
            self.assertIn("math-frac", prose_change["before_html"])
            self.assertIn("math-frac", prose_change["diff_html"])
            self.assertIn("<sub>", prose_change["clean_html"])
            table_change = next(p for p in paragraphs if p["block_kind"] == "table")
            self.assertIn("<sub>2</sub>", table_change["diff_html"])
            self.assertIn("math-block", next(p for p in paragraphs if p["block_kind"] == "math")["clean_html"])
            self.assertIn("math-raw", next(p for p in paragraphs if p["plain"].startswith("Complex:"))["clean_html"])
            cost = next(p for p in paragraphs if p["plain"].startswith("Cost $5"))
            self.assertIn("Cost $5", cost["clean_html"])
            self.assertIn("math-frac", cost["clean_html"])

        history = sp.compute_arbitrary_diff_payload(model, "en", old.name, new.name)
        history_paras = [p for sec in history["sections"] for p in sec["paragraphs"]]
        self.assertTrue(any("<sup>−4</sup>" in p["diff_html"] for p in history_paras))

    @unittest.skipUnless(shutil.which("node"), "Node is optional for template tests")
    def test_timeline_uses_actual_target_for_comment_access(self):
        template = (Path(__file__).resolve().parents[2] / "templates/workbench.html").read_text(encoding="utf-8")
        func = re.search(r"^      function openTimelineComparison\(comp\).*?^      \}", template, re.S | re.M)
        self.assertIsNotNone(func)
        harness = r"""
const assert = require('assert');
const state = {view: 'timeline', customDiffSeq: 0, customDiffByLang: {}};
const DATA = {manuscripts: [{lang: 'en', curr_rel: 'new.docx', sections: [],
    compare_baselines: [{id: 'default', use_primary: true}]}]};
const LIVE = true;
const document = {getElementById: () => ({}), querySelector: () => null};
const pickInitialSection = () => '';
const switchView = view => state.view = view;
const renderReaderBar = () => {}, renderOutline = () => {}, renderPaperStream = () => {}, renderInspector = () => {};
const requestCustomDiff = async (lang, from_rel, to_rel) => ({lang, from_rel, to_rel, sections: [], is_readonly: true});
openTimelineComparison({lang:'en', from_rel:'old.docx', to_rel:'new.docx', baseline_id:'default'});
assert.strictEqual(state.customDiffByLang.en.is_readonly, false);
state.view = 'timeline';
openTimelineComparison({lang:'en', from_rel:'first.docx', to_rel:'old.docx', baseline_id:''});
setImmediate(() => {
    assert.strictEqual(state.customDiffByLang.en.to_rel, 'old.docx');
    assert.strictEqual(state.customDiffByLang.en.is_readonly, true);
});
"""
        subprocess.run(["node", "-"], input=func.group(0) + "\n" + harness, text=True, encoding="utf-8", check=True)
