#!/usr/bin/env python3
"""Unit tests for scientific-project-viewer Day 1 engine (F1-F4 & UX guardrails)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import live_server as ls  # noqa: E402
import scan_project as sp  # noqa: E402


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


class ScanProjectTests(unittest.TestCase):
    def test_mode_switch_preserves_visible_section_and_paragraph_anchor(self) -> None:
        import re
        import shutil

        if not shutil.which("node"):
            self.skipTest("node not available on PATH")
        template = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"
        source = template.read_text(encoding="utf-8")

        def extract(name: str) -> str:
            match = re.search(r"^      function " + name + r"\([\s\S]*?^      \}", source, re.M)
            self.assertIsNotNone(match, name)
            return match.group(0)

        harness = r"""
const assert = require('assert');
function node(dataset, top, height, children = []) {
  return {dataset, getBoundingClientRect: () => ({top, height}),
    querySelectorAll: selector => selector.includes('[data-para-idx]') ? children : []};
}
const state = {bilingual:false};
const originalRows = [node({paraIdx:'6'}, 85, 130), node({paraIdx:'7'}, 190, 90)];
const originalBlock = node({secBlock:'sec-41'}, 20, 900, originalRows);
const pane = {scrollTop:900, scrollHeight:3000, clientHeight:500,
  getBoundingClientRect:() => ({top:40}), querySelectorAll:() => [currentBlock]};
const streamChildren = [];
const document = {
  getElementById: id => id === 'reader-scroll' ? pane : id === 'block-sec-41' ? currentBlock :
    id === 'paper-stream' ? {appendChild: child => streamChildren.push(child)} : null,
  createElement: () => ({style:{}})
};
let currentBlock = originalBlock;
""" + extract("captureModeScrollAnchor") + "\n" + extract("restoreModeScrollAnchor") + r"""
const anchor = captureModeScrollAnchor();
assert.deepStrictEqual(JSON.parse(JSON.stringify(anchor)), {
  atStart:false, sectionId:'sec-41', paraIdx:'6', fraction:0.5, sectionOffset:130
});

// Paragraph 6 is a deleted paragraph and is absent after returning to the clean view.
const cleanRows = [node({paraIdx:'5'}, -20, 150), node({paraIdx:'7'}, 120, 180)];
currentBlock = node({secBlock:'sec-41'}, -80, 700, cleanRows);
pane.scrollTop = 900;
restoreModeScrollAnchor(anchor);
assert.strictEqual(pane.scrollTop, 960);
assert.strictEqual(streamChildren.length, 0);

// A late paragraph near the end can need temporary room to preserve its viewport position.
pane.scrollTop = 700;
pane.scrollHeight = 1250;
cleanRows[1] = node({paraIdx:'7'}, 900, 180);
restoreModeScrollAnchor(anchor);
assert.strictEqual(pane.scrollTop, 1540);
assert.strictEqual(streamChildren.length, 1);
assert.strictEqual(streamChildren[0].style.height, '790px');

pane.scrollTop = 0;
assert.strictEqual(captureModeScrollAnchor().atStart, true);
restoreModeScrollAnchor({atStart:true});
assert.strictEqual(pane.scrollTop, 0);

// A mode button can also leave bilingual view, whose paragraph anchors are columns.
state.bilingual = true;
pane.scrollTop = 900;
currentBlock = node({secBlock:'sec-41'}, -10, 800, [node({paraIdx:'8'}, 70, 160)]);
const bilingualAnchor = captureModeScrollAnchor();
assert.strictEqual(bilingualAnchor.paraIdx, '8');
state.bilingual = false;
currentBlock = node({secBlock:'sec-41'}, 0, 900, [node({paraIdx:'8'}, 130, 200)]);
restoreModeScrollAnchor(bilingualAnchor);
assert.strictEqual(pane.scrollTop, 980);
"""
        subprocess.run(["node", "-"], input=harness, text=True, encoding="utf-8", check=True)

    def test_scoped_comment_inbox_round_trip(self) -> None:
        common = dict(comment_id="c1", body="check", file="study.md", section_id="sec1")
        points = [dict(section_id="sec1", para_index=2, quote="later", char_start=7, char_end=12,
                       prefix="before ", suffix=" after"), dict(section_id="sec2", para_index=1)]
        for kind in ("document", "section", "heading", "title", "table", "caption", "gap",
                     "range", "linked", "cell", "revision", "figure"):
            with self.subTest(kind=kind):
                raw = dict(common, target_type=kind, points=points, para_index=2, row=1, column=3,
                           diff_index=2, before="old", after="new", baseline="v1", figure="Fig. 1",
                           region=[200, 300, 400, 500])
                item = ls.sanitize_comment_item(raw)
                self.assertIsNotNone(item)
                self.assertEqual(item, ls.sanitize_comment_item(item))
                if kind in ("document", "section", "heading", "title", "revision"):
                    self.assertNotIn("para_index", item)
                if kind == "section":
                    self.assertTrue(item["include_subsections"])
                if kind in ("linked", "range"):
                    self.assertEqual(item["points"][1]["section_id"], "sec2")
                if kind == "linked":
                    self.assertEqual(item["points"][0]["char_start"], 7)
                    self.assertEqual(item["points"][0]["suffix"], " after")
                if kind == "figure":
                    self.assertEqual(item["region"], raw["region"])
        for bad in [dict(target_type="figure", figure="Fig. 1", region=[9999,0,2,1]),
                    dict(target_type="range", points=points[:1]), dict(target_type="linked", points=points*33),
                    dict(target_type="linked", points=[dict(points[0], char_end=6), points[1]]),
                    dict(target_type="cell", row=-1, column=2), dict(target_type="revision", diff_index=True)]:
            self.assertIsNone(ls.sanitize_comment_item({**common, **bad}))

    def test_f4_no_git_no_ledger_bilingual_and_version_diff(self) -> None:
        """F4: Plain folder without .git or AI ledgers still detects EN/ZH anchors and diffs v1 -> v2."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "plain_paper"
            v1_en = (
                "# Synthetic Study\n\n"
                "## Abstract\n\n"
                "Porosity measurements show a steady trend across three zones. " * 25
                + "\n\n## 1. Introduction\n\n"
                "Natural pore networks control flow pathways in sandstone aquifers. " * 30
            )
            v2_en = v1_en.replace("steady trend", "sharp decline").replace(
                "control flow pathways", "govern reactive transport"
            )
            v1_zh = (
                "# 合成研究论文\n\n"
                "## 摘要\n\n"
                "孔隙度测试在三个微区呈现稳定趋势，影响流体运移路径与反应效率。" * 25
                + "\n\n## 1. 引言\n\n"
                "天然孔隙网络决定砂岩含水层中的渗流通道分布特征。" * 25
            )
            v2_zh = v1_zh.replace("稳定趋势", "显著下降").replace("渗流通道", "反应输运通道")

            write_text(root / "manuscript_v1.md", v1_en)
            write_text(root / "manuscript_v2.md", v2_en)
            write_text(root / "manuscript_v1_zh.md", v1_zh)
            write_text(root / "manuscript_v2_zh.md", v2_zh)
            write_text(root / "manuscript_v0.md", v1_en)

            model = sp.analyze_project(root)
            html_out = sp.render_html_document(model)

            self.assertFalse(model["has_git"])
            active_rels = {e.rel_path for e in model["active_list"]}
            self.assertEqual(active_rels, {"manuscript_v2.md", "manuscript_v2_zh.md"})

            diff_map = {d.lang: d for d in model["diffs"]}
            self.assertIn("en", diff_map)
            self.assertIn("zh", diff_map)
            self.assertEqual(diff_map["en"].pair_label, "v1 → v2")
            self.assertEqual(diff_map["zh"].pair_label, "v1 → v2")
            self.assertGreater(diff_map["en"].total_added, 0)
            self.assertGreater(diff_map["zh"].total_added, 0)

            # Older v0 is archive candidate, while v1 (prev) and v2 (curr) are protected
            archive_rels = {a.rel_path for a in model["archives"]}
            self.assertIn("manuscript_v0.md", archive_rels)
            self.assertNotIn("manuscript_v1.md", archive_rels)
            self.assertNotIn("manuscript_v2.md", archive_rels)

            # No Git jargon or empty decision payload in rendered HTML
            self.assertNotIn("HEAD", html_out)
            self.assertNotIn("untracked", html_out)
            self.assertEqual(model["decisions"], [])

    def test_f1_referenced_assets_never_archived(self) -> None:
        """F1: Assets referenced by manuscript must never enter archive candidates."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ref_guard"
            body = (
                "# Paper\n\n## Abstract\n\n"
                "We analyze figure Fig01_overview.png and table sample_old.csv in detail. " * 40
            )
            write_text(root / "manuscript_v2.md", body)
            write_text(root / "data" / "sample_old.csv", "a,b\n1,2\n")
            write_text(root / "data" / "unused_backup.csv", "a,b\n3,4\n")
            (root / "figs").mkdir(parents=True, exist_ok=True)
            (root / "figs" / "Fig01_overview.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)

            model = sp.analyze_project(root)
            archive_rels = {a.rel_path for a in model["archives"]}
            self.assertNotIn("data/sample_old.csv", archive_rels)
            self.assertNotIn("figs/Fig01_overview.png", archive_rels)
            self.assertIn("data/unused_backup.csv", archive_rels)

    def test_f2_ledger_noise_folded_below_manuscript_diff(self) -> None:
        """F2: AI ledger edits fold into secondary details; manuscript diff stays primary."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "git_repo"
            root.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)

            base_ms = "# Demo\n\n## Abstract\n\n" + ("Initial quantitative finding on porosity. " * 40)
            write_text(root / "manuscript_v3.md", base_ms)
            for name in ("TASK_MANAGER.md", "CHANGELOG.md", "RESEARCH_LOG.md", "AGENTS.md"):
                write_text(root / name, "initial\n")

            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)

            # Modify manuscript + 4 ledgers
            write_text(root / "manuscript_v3.md", base_ms.replace("Initial", "Updated", 1))
            for name in ("TASK_MANAGER.md", "CHANGELOG.md", "RESEARCH_LOG.md", "AGENTS.md"):
                write_text(root / name, "updated\n")

            model = sp.analyze_project(root)
            html_out = sp.render_html_document(model)

            self.assertTrue(model["has_git"])
            self.assertEqual(len(model["noise_changes"]), 4)
            self.assertEqual(model["diffs"][0].source_kind, "workspace")
            self.assertIn("上次保存 → 当前修改", html_out)
            self.assertIn("TASK_MANAGER.md", html_out)
            self.assertIn('del class=\\"d\\"', html_out)

    def test_f3_readonly_guarantee_and_temp_output(self) -> None:
        """F3: Running CLI never writes, modifies, or deletes any file inside target root."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "readonly_target"
            write_text(root / "paper_v1.md", "# Title\n\n## Abstract\n\n" + ("Text content here. " * 50))
            before = sorted((p.relative_to(root).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*"))

            out_html = Path(tmp) / "preview.html"
            rc = sp.main(["--root", str(root), "--out", str(out_html)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_html.is_file())

            after = sorted((p.relative_to(root).as_posix(), p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*"))
            self.assertEqual(before, after)

    def test_mixed_cjk_english_diff_and_similarity_circuit_breaker(self) -> None:
        """Word-level diff preserves English words & Chinese chars, and breaks on unrelated rewrites."""
        res = sp.diff_paragraph_pair(
            "孔隙连通率从 73.2% 下降至 8.2%，表明 Z-axis 通道受限。",
            "孔隙连通率从 73.2% 骤降至 8.2%，表明 vertical Z-axis 通道受限。",
        )
        self.assertEqual(len(res), 1)
        self.assertIn('<del class="d">下</del><ins class="i">骤</ins>降', res[0].html_content)
        self.assertIn('<ins class="i">vertical </ins>', res[0].html_content)

        # Unicode scientific symbols (µ, ³, _, α, é) must never be dropped by TOKEN_RE
        sample = "15 µm 孔隙与 1000³ 体素、01_主稿、α-石英及 résumé 均完整保留。"
        self.assertEqual("".join(sp.TOKEN_RE.findall(sample)), sample)
        sci_diff = sp.diff_paragraph_pair(sample, sample.replace("15 µm", "3 µm"))
        self.assertIn("µm", sci_diff[0].html_content)
        self.assertIn("1000³", sci_diff[0].html_content)
        self.assertEqual(sci_diff[0].measurement_changes, [{"before": "15 µm", "after": "3 µm"}])
        self.assertIn("01_主稿", sci_diff[0].html_content)

        # Unrelated paragraphs should split into clean delete + insert instead of zebra noise
        unrelated = sp.diff_paragraph_pair(
            "Alpha beta gamma delta epsilon zeta eta theta.",
            "完全不相关的中文段落内容用于验证低相似度熔断机制。",
        )
        self.assertEqual([p.kind for p in unrelated], ["delete", "insert"])

    def test_measurement_changes_follow_selected_versions_and_aligned_cells(self) -> None:
        base = (
            "# Synthetic porosity study\n\n## Results\n\n"
            "In the imaged domain the median grain diameter was 15 µm.\n\n"
            "The interpretation of the measured domains was qualitative.\n\n"
            "| Sample | U concentration |\n| --- | --- |\n"
            "| A | 15 ppm |\n| B | 21 ppm |\n"
        )
        second = base.replace("15 µm", "3 µm").replace("15 ppm", "15 ppb")
        third = second.replace("3 µm", "5 µm").replace("qualitative", "tentative")

        def entries(payload):
            return [
                change
                for section in payload["sections"]
                for paragraph in section["paragraphs"]
                for change in paragraph.get("measurement_changes", [])
            ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [f"manuscript_v{i}.md" for i in (1, 2, 3)]
            for path, contents in zip(paths, (base, second, third)):
                write_text(root / path, contents)
            model = sp.analyze_project(root, manuscript_override=paths[-1])
            manuscript = sp.build_workbench_payload(model)["manuscripts"][0]
            self.assertEqual(entries(manuscript), [{"before": "3 µm", "after": "5 µm"}])

            history = sp.compute_arbitrary_diff_payload(model, "en", paths[0], paths[1])
            self.assertTrue(history["is_readonly"])
            self.assertEqual(entries(history), [
                {"before": "15 µm", "after": "3 µm"},
                {"before": "15 ppm", "after": "15 ppb", "row": 0, "col": 1},
            ])
            share = sp.build_workbench_payload(model, share_mode=True)["manuscripts"][0]
            self.assertEqual(entries(share), entries(manuscript))
            self.assertEqual(len(share["compare_baselines"]), 1)
            self.assertEqual(share["all_versions"], [])

            # Reordering row keys does not provide a defensible before/after cell mapping.
            reordered = "| Sample | U |\n| --- | --- |\n| B | 21 ppm |\n| A | 15 ppb |"
            original = "| Sample | U |\n| --- | --- |\n| A | 15 ppm |\n| B | 21 ppm |"
            self.assertEqual(sp.diff_paragraph_pair(original, reordered)[0].measurement_changes, [])

    def test_index_companion_classification_excludes_scripts(self) -> None:
        """Index companion parser must not misclassify helper .py scripts as Word exports."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "idx_repo"
            write_text(root / "01_主稿" / "manuscript_v2.md", "# T\n\n## Abstract\n\n" + ("word " * 500))
            write_text(root / "01_主稿" / "Supplementary_Material_v2.md", "# SM\n")
            write_text(root / "scripts" / "sm_to_docx.py", "print('ok')\n")
            write_text(
                root / "outputs" / "INDEX.md",
                "# Index\n\n## 主稿入口\n"
                "- **日常入口**：`01_主稿/manuscript_v2.md`\n"
                "- **投稿附件汇总入口**：`01_主稿/Supplementary_Material_v2.md`（导出工具 `scripts/sm_to_docx.py`）\n",
            )
            model = sp.analyze_project(root)
            comp_rels = {c.rel_path: c.role for c in model["companions"]}
            self.assertNotIn("scripts/sm_to_docx.py", comp_rels)
            self.assertEqual(comp_rels.get("01_主稿/Supplementary_Material_v2.md"), "补充材料")

    def test_plan_b_ledger_exact_anchor_stale_fallback_and_comment_result(self) -> None:
        """Plan B: Append-only revision_ledger.jsonl binds exact quotes, marks stale quotes, and tracks supersede/comment_result."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ledger_repo"
            body = (
                "# Study\n\n## Abstract\n\n"
                "We use precise measurement-scoped phrasing for pore percolation across the core. " * 25
                + "\n\n## 4.3 Implications\n\n"
                + ("Reactive transport depends on pitchblende-leaner Zone B pathways. " * 25)
            )
            write_text(root / "01_主稿" / "manuscript_v2.md", body)
            ledger_lines = [
                '{"event_id":"evt-1","event_type":"revision","date":"2026-12-10","from_version":"v1","to_version":"v2","target_type":"paragraph","section":"4.3","anchor":{"quote":"pitchblende-leaner Zone B"},"reason_tag":"去防御性写作","why":"改用客观相对口径"}',
                '{"event_id":"evt-2","event_type":"revision","date":"2026-12-09","from_version":"v0","to_version":"v1","target_type":"paragraph","section":"4.3","anchor":{"quote":"nonexistent old phrase"},"reason_tag":"早期修改","why":"旧版过渡句"}',
                '{"event_id":"evt-3","event_type":"supersede","date":"2026-12-10","to_version":"v2","ref_event_id":"evt-2","why":"已被新表述替代"}',
                '{"event_id":"evt-4","event_type":"comment_result","date":"2026-12-11","comment_id":"cmt-01","to_version":"v2","resolution":"applied","why":"已按批注完成修改"}',
                '{"event_id":"evt-5","event_type":"revision","date":"2026-12-10","to_version":"v2","target_type":"figure","figure":"Fig. 1","reason_tag":"图件重绘","why":"按期刊规范统一纯白底与比例尺"}',
            ]
            write_text(root / "outputs" / "revision_ledger.jsonl", "\n".join(ledger_lines) + "\n")

            model = sp.analyze_project(root)
            payload = sp.build_workbench_payload(model)
            ms = payload["manuscripts"][0]
            sec_43 = next(s for s in ms["sections"] if s["key"] == "4.3")
            states = {r["event_id"]: (r["match_state"], r["superseded"]) for r in sec_43["reasons"]}
            self.assertEqual(states["evt-1"], ("exact", False))
            self.assertEqual(states["evt-2"], ("stale", True))
            self.assertIn("cmt-01", payload["comment_results"])
            self.assertEqual(payload["comment_results"]["cmt-01"]["resolution"], "applied")
            self.assertEqual(len(model["history"]["figure_timelines"]["Fig. 1"]), 1)

    def test_clean_md_and_timeline_version_precision(self) -> None:
        """Markdown/LaTeX cleanup strips raw escapes, and timeline does not mis-extract old versions from prose."""
        cleaned = sp.render_inline_md(sp.html.escape(sp.clean_md_source(r"公式 $N_{A\to B}$ 与 `manuscript_v37.md` 及 \* 标注")))
        self.assertNotIn("`", cleaned)
        self.assertNotIn(r"\*", cleaned)
        self.assertNotIn("$", cleaned)
        self.assertIn("→", cleaned)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tl_repo"
            write_text(
                root / "outputs" / "INDEX.md",
                "# Index\n\n| ID | 成果 | 位置 | 日期 | 状态 | 说明 |\n|---|---|---|---|---|---|\n"
                "| O-058 | 目录清理与 Git 基线化 | `.gitignore` | 2026-12-08 | 当前 | 清理了旧的 v14–v33 过程稿 |\n",
            )
            hist = sp.extract_project_history(root, [])
            self.assertEqual(len(hist["timeline"]), 1)
            self.assertEqual(hist["timeline"][0]["version"], "—")

    def test_chinese_journal_structure_and_docx_fallback(self) -> None:
        """Chinese-only manuscript without _zh suffix is detected as zh with clean section split; .docx fallback works safely."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cn_paper"
            cn_body = (
                "# 中文论文标题测试*\n\n"
                "<!-- 双盲初审说明 -->\n\n"
                "摘 要：" + ("泥岩地球化学特征与古环境演变规律分析。" * 20) + "\n\n"
                "---\n\n"
                "# English Title Here\n\n"
                "Abstract: " + ("Geochemical proxies constrain palaeoenvironment. " * 20) + "\n\n"
                "---\n\n"
                "陆相沉积盆地中的细粒沉积物记录了区域古气候演变过程。" * 15 + "\n\n"
                "## 1 区域地质背景\n\n"
                "研究区发育完整中侏罗统地层（图1、图2）。" * 20 + "\n"
            )
            write_text(root / "01_主稿" / "manuscript_v01.md", cn_body)
            write_text(
                root / "outputs" / "INDEX.md",
                "# 成果索引\n\n## 主稿入口\n- **日常唯一入口**：`01_主稿/manuscript_v01.md`\n",
            )
            write_text(root / "VENUE-PROFILE.md", "# 《古地理学报》期刊规范\n")

            model = sp.analyze_project(root)
            self.assertEqual(model["venue"], "《古地理学报》")
            self.assertEqual(len(model["active_list"]), 1)
            self.assertEqual(model["active_list"][0].lang, "zh")

            headings = [s.heading for s in model["diffs"][0].sections]
            self.assertIn("摘要", headings)
            self.assertIn("英文摘要", headings)
            self.assertIn("引言", headings)
            self.assertIn("1 区域地质背景", headings)

            # Bounded .docx fallback when no .md exists
            docx_root = Path(tmp) / "docx_only"
            docx_root.mkdir()
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>1 引言</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>' + ("杂色泥岩成因与沉积环境分析正文内容。" * 25) + '</w:t></w:r></w:p>'
                "</w:body></w:document>"
            )
            with zipfile.ZipFile(docx_root / "论文初稿_v1.docx", "w") as zf:
                zf.writestr("word/document.xml", doc_xml)

            docx_model = sp.analyze_project(docx_root)
            self.assertEqual(len(docx_model["active_list"]), 1)
            self.assertEqual(docx_model["active_list"][0].ext, ".docx")
            self.assertEqual(docx_model["active_list"][0].lang, "zh")

    def test_drafts_persist_separately_and_reject_stale_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "paper"
            root.mkdir()
            inbox = Path(tmp) / "outside" / "comments.json"

            def start():
                return ls.LiveWorkbenchState(root, inbox, sp.SKIP_DIRS, sp.analyze_project,
                                             sp.build_workbench_payload,
                                             Path(__file__).resolve().parents[2] / "templates" / "workbench.html")

            state = start()
            body = "  未完成的意见\n" + "草" * 16001
            draft = dict(slot="review", comment_id="draft1", target_type="paragraph",
                         section_id="s1", para_index=3, body=body, quote="original")
            self.assertEqual(state.drafts({"stamp": 10, "items": [draft]})[0], 200)
            self.assertFalse(inbox.exists())
            self.assertEqual(list(root.iterdir()), [])
            restarted = start()
            saved = restarted.drafts()[1]["items"][0]
            self.assertEqual((saved["body"], saved["para_index"]), (body, 3))
            self.assertEqual(restarted.read_comments()[1]["comments"], [])
            self.assertEqual(restarted.drafts({"stamp": 9, "items": []})[0], 409)
            self.assertEqual(restarted.drafts({"stamp": 11, "items": [{}]})[0], 400)
            self.assertEqual(restarted.drafts()[1]["items"][0], saved)
            self.assertEqual(restarted.drafts({"stamp": 12, "items": []})[0], 200)
            self.assertEqual(start().drafts()[1]["items"], [])
            restarted.draft_path.write_text("corrupted", encoding="utf-8")
            self.assertEqual(restarted.drafts({"stamp": 13, "items": []})[0], 500)
            self.assertEqual(restarted.draft_path.read_text(encoding="utf-8"), "corrupted")

    def test_live_server_security_comments_atomic_and_hot_ping(self) -> None:
        """Live --serve enforces Origin/CSRF, persists comments atomically outside target repo, and detects file edits."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "live_target"
            ms_path = root / "01_主稿" / "manuscript_v1.md"
            write_text(ms_path, "# 测试论文\n\n## 摘要\n\n" + ("中文测试正文段落内容。" * 40))
            inbox = Path(tmp) / "outside_inbox" / "comments.json"
            tpl = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"

            state = ls.LiveWorkbenchState(
                root=root,
                inbox_path=inbox,
                skip_dirs=sp.SKIP_DIRS,
                analyze_fn=sp.analyze_project,
                payload_fn=sp.build_workbench_payload,
                template_path=tpl,
            )
            server = ls.create_live_server(state, port=0)
            port = server.server_port
            th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            th.start()
            base_url = f"http://127.0.0.1:{port}"
            try:
                # 1. GET /api/ping returns no-store & rev_token
                with urllib.request.urlopen(f"{base_url}/api/ping") as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("no-store", resp.headers.get("Cache-Control", ""))
                    ping1 = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(ping1["rev_token"])

                # 2. Cross-origin POST rejected with 403
                bad_req = urllib.request.Request(
                    f"{base_url}/api/comments",
                    data=b'{"comments":[]}',
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Origin": "https://evil.example",
                        "X-SPV-Token": state.csrf_token,
                    },
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_req)
                self.assertEqual(ctx.exception.code, 403)

                # 3. Valid same-origin POST persists atomically outside target repo
                draft_req = urllib.request.Request(
                    f"{base_url}/api/drafts", data=b'{"stamp":1,"items":[]}',
                    headers={"Content-Type": "application/json", "Origin": base_url})
                with self.assertRaises(urllib.error.HTTPError) as blocked:
                    urllib.request.urlopen(draft_req)
                self.assertEqual(blocked.exception.code, 403)
                draft_req.add_header("X-SPV-Token", state.csrf_token)
                with urllib.request.urlopen(draft_req) as resp:
                    self.assertEqual(json.load(resp)["stamp"], 1)
                with urllib.request.urlopen(f"{base_url}/api/drafts") as resp:
                    self.assertEqual(json.load(resp), {"stamp": 1, "items": []})
                self.assertFalse(inbox.exists())
                good_payload = json.dumps(
                    {
                        "base_revision": 0,
                        "comments": [{"comment_id": "cmt-1", "target_type": "paragraph", "body": "请压缩摘要"}],
                    }
                ).encode("utf-8")
                good_req = urllib.request.Request(
                    f"{base_url}/api/comments",
                    data=good_payload,
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Origin": base_url,
                        "X-SPV-Token": state.csrf_token,
                    },
                )
                with urllib.request.urlopen(good_req) as resp:
                    saved = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(saved["revision"], 1)
                self.assertTrue(inbox.is_file())

                # 4. Stale base_revision triggers 409 conflict
                stale_req = urllib.request.Request(
                    f"{base_url}/api/comments",
                    data=good_payload,
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "Origin": base_url,
                        "X-SPV-Token": state.csrf_token,
                    },
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    urllib.request.urlopen(stale_req)
                self.assertEqual(ctx2.exception.code, 409)

                # 5. Editing manuscript updates cheap ping fingerprint
                time.sleep(0.05)
                write_text(ms_path, "# 测试论文\n\n## 摘要\n\n" + ("修改后的中文正文内容。" * 42))
                state._last_fp_ts = 0.0
                with urllib.request.urlopen(f"{base_url}/api/ping") as resp:
                    ping2 = json.loads(resp.read().decode("utf-8"))
                    self.assertNotEqual(ping1["rev_token"], ping2["rev_token"])
            finally:
                server.shutdown()
                server.server_close()
                th.join(timeout=2)

    def test_rich_math_booktabs_table_and_chemical_formulas(self) -> None:
        """Display LaTeX fractions, inline Greek math, booktabs tables, and chemical scripts render cleanly offline."""
        from rich_render import render_rich_block

        kind_m, html_m = render_rich_block(
            r"$$\text{CIA} = 100 \times \frac{\text{Al}_2\text{O}_3}{\text{Al}_2\text{O}_3 + \text{CaO}^* + \text{Na}_2\text{O} + \text{K}_2\text{O}}$$  (1)"
        )
        self.assertEqual(kind_m, "math")
        self.assertIn("math-frac", html_m)
        self.assertIn("<sub>2</sub>", html_m)
        self.assertIn("(1)", html_m)
        self.assertNotIn(r"\frac", html_m)
        self.assertNotIn(r"\text", html_m)

        kind_t, html_t = render_rich_block(
            "| 指标 | 紫红色系 |\n|---|---:|\n| Al2O3 / % | 17.18 |\n| Fe3+/Fe2+ | 9.14 |"
        )
        self.assertEqual(kind_t, "table")
        self.assertIn('<table class="sci-table">', html_t)
        self.assertIn("Al<sub>2</sub>O<sub>3</sub>", html_t)
        self.assertIn("Fe<sup>3+</sup>/Fe<sup>2+</sup>", html_t)

        _, html_p = render_rich_block(r"参数 $(\text{La}/\text{Yb})_\text{N}$ 与 $\delta\text{Eu}$ 及 $\Delta\text{U}$。")
        self.assertIn("δ", html_p)
        self.assertIn("Δ", html_p)
        self.assertNotIn("$", html_p)

    def test_index_inline_prev_reference_does_not_swap_active_anchor(self) -> None:
        """Index line containing both current anchor and inline '上版对照' must keep anchor vs prev in exact order."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "inline_prev_repo"
            v1_en = "# Study\n\n## Abstract\n\n" + ("Initial porosity characterization across core zones. " * 30)
            v2_en = v1_en.replace("Initial", "In-situ calibrated", 1)
            v1_zh = "# 研究论文\n\n## 摘要\n\n" + ("早期孔隙表征记录了微区结构差异与流体运移特征。" * 30)
            v2_zh = v1_zh.replace("早期", "原位校准", 1)

            write_text(root / "01_主稿" / "manuscript_v1.md", v1_en)
            write_text(root / "01_主稿" / "manuscript_v2.md", v2_en)
            write_text(root / "01_主稿" / "manuscript_v1_zh.md", v1_zh)
            write_text(root / "01_主稿" / "manuscript_v2_zh.md", v2_zh)
            write_text(
                root / "outputs" / "INDEX.md",
                "# 成果索引\n\n## 主稿入口\n"
                "- **日常快速迭代唯一入口（Markdown）**：`01_主稿/manuscript_v2.md`（上版对照为 `01_主稿/manuscript_v1.md`）\n"
                "- **同步中文审阅入口（Markdown）**：`01_主稿/manuscript_v2_zh.md`（上版对照为 `01_主稿/manuscript_v1_zh.md`）\n",
            )

            model = sp.analyze_project(root)
            active_by_lang = {e.lang: e.rel_path for e in model["active_list"]}
            self.assertEqual(active_by_lang["en"], "01_主稿/manuscript_v2.md")
            self.assertEqual(active_by_lang["zh"], "01_主稿/manuscript_v2_zh.md")
            diff_map = {d.lang: d for d in model["diffs"]}
            self.assertEqual(diff_map["en"].pair_label, "v1 → v2")
            self.assertEqual(diff_map["zh"].pair_label, "v1 → v2")

    def test_gitignored_regenerated_figure_detected_in_workspace_substantive(self) -> None:
        """Figures ignored by .gitignore but regenerated after latest Git commit still surface as workspace updates."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fig_mtime_repo"
            root.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)

            write_text(root / ".gitignore", "*.png\n")
            write_text(root / "manuscript_v1.md", "# Study\n\n## Abstract\n\n" + ("Results shown in Fig. 1. " * 40))
            (root / "figs").mkdir(parents=True, exist_ok=True)
            fig_path = root / "figs" / "Fig01_Overview.png"
            fig_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)

            subprocess.run(["git", "add", ".gitignore", "manuscript_v1.md"], cwd=root, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)

            # Set figure mtime strictly newer than latest commit without waiting
            head_ts = int(subprocess.check_output(["git", "log", "-1", "--format=%ct"], cwd=root, text=True).strip())
            future_ts = head_ts + 30
            import os
            os.utime(fig_path, (future_ts, future_ts))

            model = sp.analyze_project(root)
            self.assertIn(("图件更新", "figs/Fig01_Overview.png"), model["workspace_substantive"])

    def test_figure_history_snapshots_collected_without_polluting_active_or_archives(self) -> None:
        """Figure snapshots under _history/<stem>/ attach as figure.versions and never leak into active figures or archives."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fig_hist_repo"
            write_text(root / "manuscript_v2.md", "# Study\n\n## Abstract\n\n" + ("See Fig. 1 for layout. " * 40))
            png_stub = b"\x89PNG\r\n\x1a\n" + b"0" * 64
            figs_dir = root / "03_图表" / "终版矢量图"
            figs_dir.mkdir(parents=True, exist_ok=True)
            (figs_dir / "Fig01_Overview.png").write_bytes(png_stub)
            hist_dir = figs_dir / "_history" / "Fig01_Overview"
            hist_dir.mkdir(parents=True, exist_ok=True)
            (hist_dir / "v1_20261210_110000.png").write_bytes(png_stub + b"1")
            (hist_dir / "20261215_220000.png").write_bytes(png_stub + b"2")

            model = sp.analyze_project(root)
            self.assertEqual(len(model["figures"]), 1)
            fig = model["figures"][0]
            self.assertEqual(fig.label, "Fig. 1")
            self.assertEqual(len(fig.versions), 2)
            labels = [v.label for v in fig.versions]
            self.assertIn("v1 · 2026-12-10", labels)
            self.assertIn("2026-12-15 22:00", labels)

            # History snapshots must never be classified as archive garbage
            archive_rels = {a.rel_path for a in model["archives"]}
            self.assertFalse(any("_history" in r for r in archive_rels))

            payload = sp.build_workbench_payload(model)
            self.assertEqual(len(payload["figures"][0]["versions"]), 2)

    def test_multi_version_compare_baselines_and_inline_comment_edit(self) -> None:
        """Multi-version manuscripts expose historical compare_baselines (e.g. v1->v3) and inline comment editing hooks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "multi_ver_repo"
            v1 = "# Study\n\n## Abstract\n\n" + ("Initial sandstone porosity was measured across zones. " * 25)
            v2 = v1.replace("Initial sandstone porosity", "Measured sandstone porosity", 1)
            v3 = v2.replace("across zones", "across three micro-domains", 1)
            write_text(root / "01_主稿" / "manuscript_v1.md", v1)
            write_text(root / "01_主稿" / "manuscript_v2.md", v2)
            write_text(root / "01_主稿" / "manuscript_v3.md", v3)

            model = sp.analyze_project(root)
            payload = sp.build_workbench_payload(model)
            html_out = sp.render_html_document(model)

            ms = payload["manuscripts"][0]
            self.assertEqual(ms["pair_label"], "v2 → v3")
            baselines = ms["compare_baselines"]
            self.assertEqual(len(baselines), 2)
            self.assertEqual(baselines[0]["pair_label"], "v2 → v3")
            self.assertTrue(baselines[0]["use_primary"])
            self.assertEqual(baselines[1]["pair_label"], "v1 → v3")
            self.assertFalse(baselines[1]["use_primary"])
            self.assertGreater(baselines[1]["total_added"], baselines[0]["total_added"])

            # Rendered HTML includes version switcher and inline comment editing UI hooks
            self.assertIn("sel-compare-base", html_out)
            self.assertIn("data-edit-cmt", html_out)
            self.assertIn("saveEditedComment", html_out)

    def test_timeline_uses_exact_manuscript_paths_and_available_pairs(self) -> None:
        root = SCRIPTS_DIR.parent / "fixtures" / "synthetic-paper"
        model = sp.analyze_project(root)
        model["history"]["timeline"].extend([
            {"id": "ambiguous", "version": "v3"},
            {"id": "unique", "version": "v1"},
            {"id": "missing", "version": "v1", "location": "versions/missing_v1.md"},
            {"id": "outside", "version": "v1", "location": "../manuscript_v1.md"},
        ])

        for live in (False, True):
            with self.subTest(live=live):
                payload = sp.build_workbench_payload(model, live_asset_mode=live)
                rows = {row["id"]: row for row in payload["timeline"]}
                chinese = rows["O-004"]["comparison"]
                english = rows["O-003"]["comparison"]
                self.assertEqual(chinese["lang"], "zh")
                self.assertTrue(chinese["to_rel"].endswith("manuscript_v3_zh.md"))
                self.assertEqual(english["lang"], "en")
                self.assertTrue(english["to_rel"].endswith("manuscript_v3.md"))
                v2 = rows["O-002"]["comparison"]
                self.assertEqual(v2["pair_label"], "v1 → v2" if live else "v2 → v3")
                self.assertEqual(v2["baseline_id"], "" if live else "default")
                self.assertEqual(rows["unique"]["comparison"]["pair_label"], "v1 → v3")
                for row_id in ("ambiguous", "missing", "outside"):
                    self.assertNotIn("comparison", rows[row_id])
                    self.assertNotIn("location", rows[row_id])

        self.assertEqual(sp.build_workbench_payload(model, share_mode=True)["timeline"], [])

    def test_live_arbitrary_diff_api_security_and_version_titles(self) -> None:
        """Live /api/diff computes arbitrary vA->vB diffs with readonly flag, attaches INDEX titles, and rejects unknown paths."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "arb_diff_repo"
            v1 = "# Study\n\n## Abstract\n\n" + ("Initial porosity text in version one. " * 25)
            v2 = v1.replace("version one", "version two", 1)
            v3 = v2.replace("Initial porosity", "Updated porosity", 1)
            write_text(root / "01_主稿" / "manuscript_v1.md", v1)
            write_text(root / "01_主稿" / "manuscript_v2.md", v2)
            write_text(root / "01_主稿" / "manuscript_v3.md", v3)
            write_text(
                root / "outputs" / "INDEX.md",
                "# Index\n\n| ID | 成果 | 位置 | 日期 | 状态 | 说明 |\n|---|---|---|---|---|---|\n"
                "| O-001 | 初稿结构建立 v1 | `01_主稿/manuscript_v1.md` | 2026-12-01 | 历史 | v1 |\n"
                "| O-002 | 讨论重构精修 v2 | `01_主稿/manuscript_v2.md` | 2026-12-02 | 上版 | v2 |\n"
                "| O-003 | 终版语感定调 v3 | `01_主稿/manuscript_v3.md` | 2026-12-03 | 当前 | v3 |\n",
            )
            inbox = Path(tmp) / "inbox" / "comments.json"
            tpl = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"

            live_state = ls.LiveWorkbenchState(
                root=root,
                inbox_path=inbox,
                skip_dirs=sp.SKIP_DIRS,
                analyze_fn=sp.analyze_project,
                payload_fn=sp.build_workbench_payload,
                template_path=tpl,
                diff_fn=sp.compute_arbitrary_diff_payload,
            )
            server = ls.create_live_server(live_state, port=0)
            port = server.server_port
            th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            th.start()
            base_url = f"http://127.0.0.1:{port}"
            try:
                # Check version titles on payload
                with urllib.request.urlopen(f"{base_url}/api/state", timeout=3) as resp:
                    st = json.loads(resp.read().decode("utf-8"))
                ms = st["manuscripts"][0]
                self.assertEqual(len(ms["all_versions"]), 3)
                self.assertIn("讨论重构精修", ms["compare_baselines"][0]["display_label"])

                # Valid arbitrary historical diff: v1 -> v2 (readonly because v3 is active)
                q = "lang=en&from=01_%E4%B8%BB%E7%A8%BF/manuscript_v1.md&to=01_%E4%B8%BB%E7%A8%BF/manuscript_v2.md"
                with urllib.request.urlopen(f"{base_url}/api/diff?{q}", timeout=3) as resp:
                    d12 = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(d12["pair_label"], "v1 → v2")
                self.assertTrue(d12["is_readonly"])
                self.assertGreater(d12["total_added"], 0)

                # Reject arbitrary path traversal outside allowlist
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{base_url}/api/diff?lang=en&from=../secret.txt&to=01_%E4%B8%BB%E7%A8%BF/manuscript_v3.md", timeout=3)
                self.assertEqual(ctx.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                th.join(timeout=2)

    def test_p0_readonly_cli_rejects_in_root_outputs_and_index_escape(self) -> None:
        """P0: CLI refuses --out/--json/--inbox inside target root, and INDEX.md cannot escape root."""
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside_secret.md"
            write_text(outside, "# Secret\n\n## Abstract\n\n" + ("Top secret text outside root. " * 30))
            root = Path(tmp) / "paper_repo"
            ms = root / "manuscript_v1.md"
            orig_body = "# Paper\n\n## Abstract\n\n" + ("Safe manuscript text. " * 30)
            write_text(ms, orig_body)
            write_text(
                root / "outputs" / "INDEX.md",
                "# Index\n\n## 主稿入口\n- **日常入口**：`../outside_secret.md`\n",
            )

            # Out/JSON/Inbox pointing inside root must be rejected with non-zero code before writing
            self.assertEqual(sp.main(["--root", str(root), "--out", str(ms)]), 2)
            self.assertEqual(ms.read_text(encoding="utf-8"), orig_body)
            self.assertEqual(
                sp.main(["--root", str(root), "--out", str(Path(tmp) / "ok.html"), "--json", str(root / "leak.json")]),
                2,
            )
            self.assertFalse((root / "leak.json").exists())
            self.assertEqual(sp.main(["--root", str(root), "--serve", "--inbox", str(root / "inbox.json")]), 2)
            self.assertFalse((root / "inbox.json").exists())

            # Escaping path in INDEX.md must be ignored without raising or selecting outside file
            model = sp.analyze_project(root)
            self.assertEqual([e.rel_path for e in model["active_list"]], ["manuscript_v1.md"])

    def test_p0_stable_project_id_and_target_para_index_across_baselines(self) -> None:
        """P0: project_id stays stable across v1->v2 bumps, and target_idx stays invariant across diff baselines."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "stable_coords"
            v1 = "# Study\n\n## Abstract\n\nDeleted opener paragraph.\n\nKeep target paragraph zero here.\n"
            v2 = "# Study\n\n## Abstract\n\nKeep target paragraph zero here.\n"
            write_text(root / "manuscript_v1.md", v1 + (" word" * 120))
            pid_v1 = sp.analyze_project(root)["project_id"]

            write_text(root / "manuscript_v2.md", v2 + (" word" * 120))
            model_v2 = sp.analyze_project(root)
            self.assertEqual(pid_v1, model_v2["project_id"])

            payload = sp.build_workbench_payload(model_v2)
            sec = next(s for s in payload["manuscripts"][0]["sections"] if s["key"] == "abstract")
            del_paras = [p for p in sec["paragraphs"] if p["kind"] == "delete"]
            live_paras = [p for p in sec["paragraphs"] if p["kind"] != "delete"]
            self.assertTrue(del_paras)
            self.assertIsNone(del_paras[0]["target_idx"])
            self.assertEqual(live_paras[0]["target_idx"], 0)
            # Even though a deleted paragraph precedes it (diff idx=1), target_idx stays 0
            self.assertEqual(live_paras[0]["idx"], 1)

    def test_p0_replace_tail_rich_block_and_archive_reference_guard(self) -> None:
        """P0: Replace tail blocks render tables/math richly, and referenced older versions stay out of archives."""
        old_paras = ["Intro paragraph A."]
        new_paras = [
            "Completely rewritten intro paragraph B.",
            "| ColA | ColB |\n|---|---|\n| Al2O3 | 12.3 |",
        ]
        dps = sp.diff_paragraph_list_full(old_paras, new_paras)
        table_dp = next(dp for dp in dps if dp.block_kind == "table")
        self.assertIn('<table class="sci-table">', table_dp.clean_html)
        self.assertIn("Al<sub>2</sub>O<sub>3</sub>", table_dp.clean_html)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ref_old_ver"
            base = "# Paper\n\n## Abstract\n\n" + ("Method baseline text. " * 30)
            write_text(root / "manuscript_v0.md", base)
            write_text(root / "manuscript_v1.md", base + " Added v1.")
            write_text(root / "manuscript_v2.md", base + " Compared explicitly with manuscript_v0.md in appendix.")
            model = sp.analyze_project(root)
            archive_rels = {a.rel_path for a in model["archives"]}
            self.assertNotIn("manuscript_v0.md", archive_rels)

    def test_p0_plan_b_disambiguation_file_filter_and_superseded_comment_result(self) -> None:
        """P0: Plan B uses prefix/suffix & file to disambiguate duplicate quotes and drops superseded comment_results."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ledger_p0"
            en_body = (
                "# Study\n\n## 4.3 Implications\n\n"
                "First mention of Zone B shows moderate connectivity.\n\n"
                "In contrast with Zone B, chlorite rims seal narrow throats.\n"
                + ("Extra context word. " * 60)
            )
            zh_body = "# 研究\n\n## 4.3 讨论\n\n" + ("中文微区连通性讨论段落内容。" * 40)
            write_text(root / "01_主稿" / "manuscript_v2.md", en_body)
            write_text(root / "01_主稿" / "manuscript_v2_zh.md", zh_body)
            ledger_lines = [
                '{"event_id":"evt-amb","event_type":"revision","date":"2026-12-10","to_version":"v2","target_type":"paragraph","file":"01_主稿/manuscript_v2.md","section":"4.3","anchor":{"quote":"Zone B"},"reason_tag":"口径","why":"无上下文歧义句"}',
                '{"event_id":"evt-ctx","event_type":"revision","date":"2026-12-10","to_version":"v2","target_type":"paragraph","file":"01_主稿/manuscript_v2.md","section":"4.3","anchor":{"quote":"Zone B","prefix":"contrast with ","suffix":", chlorite"},"reason_tag":"口径","why":"带前后文精确定位到第二段"}',
                '{"event_id":"evt-rev-old","event_type":"revision","date":"2026-12-09","to_version":"v1","target_type":"paragraph","file":"01_主稿/manuscript_v2.md","section":"4.3","anchor":{"quote":"chlorite rims"},"reason_tag":"旧改","why":"旧版修改"}',
                '{"event_id":"evt-cr-1","event_type":"comment_result","date":"2026-12-09","comment_id":"cmt-old","to_version":"v1","resolution":"applied","ref_revision_id":"evt-rev-old","why":"旧回执"}',
                '{"event_id":"evt-sup-1","event_type":"supersede","date":"2026-12-10","to_version":"v2","ref_event_id":"evt-rev-old","why":"旧改已撤销"}',
            ]
            write_text(root / "outputs" / "revision_ledger.jsonl", "\n".join(ledger_lines) + "\n")

            model = sp.analyze_project(root)
            payload = sp.build_workbench_payload(model)
            en_ms = next(m for m in payload["manuscripts"] if m["lang"] == "en")
            zh_ms = next(m for m in payload["manuscripts"] if m["lang"] == "zh")
            en_sec = next(s for s in en_ms["sections"] if s["key"] == "4.3")
            zh_sec = next(s for s in zh_ms["sections"] if s["key"] == "4.3")

            states = {r["event_id"]: r["match_state"] for r in en_sec["reasons"]}
            self.assertEqual(states["evt-amb"], "ambiguous")
            self.assertEqual(states["evt-ctx"], "exact")
            # evt-ctx must bind specifically to paragraph index 1 (second paragraph), not paragraph 0
            p0_ids = [r["event_id"] for r in en_sec["paragraphs"][0]["reasons"]]
            p1_ids = [r["event_id"] for r in en_sec["paragraphs"][1]["reasons"]]
            self.assertNotIn("evt-ctx", p0_ids)
            self.assertIn("evt-ctx", p1_ids)
            # English-file ledger entries must not leak onto Chinese manuscript track
            self.assertEqual([r["event_id"] for r in zh_sec["reasons"] if r["event_id"]], [])
            # Superseded revision invalidates its dependent comment_result
            self.assertNotIn("cmt-old", payload["comment_results"])

    def test_p0_live_server_comment_sanitization_strict_revision_and_corrupted_inbox(self) -> None:
        """P0: Live server rejects XSS/malformed comments & missing base_revision, preserves corrupted inbox, and tracks git HEAD."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "live_p0"
            root.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)
            write_text(root / "manuscript_v1.md", "# Study\n\n## Abstract\n\n" + ("Initial text. " * 40))
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "c1"], cwd=root, check=True)

            fp1 = ls.compute_cheap_fingerprint(root, sp.SKIP_DIRS)
            # Empty commit updates .git ref without touching working files; fingerprint must change
            subprocess.run(["git", "commit", "--allow-empty", "-q", "-m", "c2"], cwd=root, check=True)
            fp2 = ls.compute_cheap_fingerprint(root, sp.SKIP_DIRS)
            self.assertNotEqual(fp1, fp2)

            tpl = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"
            with self.assertRaises(ValueError):
                ls.LiveWorkbenchState(
                    root=root,
                    inbox_path=root / "inside_inbox.json",
                    skip_dirs=sp.SKIP_DIRS,
                    analyze_fn=sp.analyze_project,
                    payload_fn=sp.build_workbench_payload,
                    template_path=tpl,
                )

            inbox = Path(tmp) / "safe_inbox" / "comments.json"
            state = ls.LiveWorkbenchState(
                root=root,
                inbox_path=inbox,
                skip_dirs=sp.SKIP_DIRS,
                analyze_fn=sp.analyze_project,
                payload_fn=sp.build_workbench_payload,
                template_path=tpl,
            )
            server = ls.create_live_server(state, port=0)
            port = server.server_port
            th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            th.start()
            base_url = f"http://127.0.0.1:{port}"
            headers = {
                "Content-Type": "application/json",
                "Origin": base_url,
                "X-SPV-Token": state.csrf_token,
            }
            try:
                # 1. Missing/non-int base_revision rejected with 400
                req_no_rev = urllib.request.Request(
                    f"{base_url}/api/comments",
                    data=b'{"base_revision":"bad","comments":[]}',
                    method="POST",
                    headers=headers,
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx1:
                    urllib.request.urlopen(req_no_rev)
                self.assertEqual(ctx1.exception.code, 400)

                # 2. Malicious non-int para_index (DOM XSS vector) rejected with 400
                xss_payload = json.dumps(
                    {
                        "base_revision": 0,
                        "comments": [
                            {
                                "comment_id": "cmt-xss",
                                "target_type": "paragraph",
                                "para_index": '0"><img src=x onerror=alert(1)>',
                                "body": "test",
                            }
                        ],
                    }
                ).encode("utf-8")
                req_xss = urllib.request.Request(f"{base_url}/api/comments", data=xss_payload, method="POST", headers=headers)
                with self.assertRaises(urllib.error.HTTPError) as ctx2:
                    urllib.request.urlopen(req_xss)
                self.assertEqual(ctx2.exception.code, 400)

                # 3. Corrupted inbox file returns 500 and is never overwritten
                write_text(inbox, "{corrupted json!!!")
                with self.assertRaises(urllib.error.HTTPError) as ctx3:
                    urllib.request.urlopen(f"{base_url}/api/comments")
                self.assertEqual(ctx3.exception.code, 500)
                self.assertEqual(inbox.read_text(encoding="utf-8"), "{corrupted json!!!")
            finally:
                server.shutdown()
                server.server_close()
                th.join(timeout=2)

    def test_p1_cli_overrides_and_cross_directory_version_pairing(self) -> None:
        """P1: Cross-directory version pairing works, review papers are not penalized, and CLI overrides work."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cross_dir_review"
            v1 = "# Literature Review\n\n## Abstract\n\n" + ("Earlier synthesis of porous media studies. " * 30)
            v2 = v1.replace("Earlier synthesis", "Comprehensive updated synthesis", 1)
            alt = "# Alternative Draft\n\n## Abstract\n\n" + ("Alternate manuscript track content. " * 30)
            write_text(root / "versions" / "literature_review_v1.md", v1)
            write_text(root / "drafts" / "literature_review_v2.md", v2)
            write_text(root / "alt_draft.md", alt)

            model = sp.analyze_project(root)
            self.assertEqual([e.rel_path for e in model["active_list"]], ["drafts/literature_review_v2.md"])
            self.assertEqual(model["diffs"][0].pair_label, "v1 → v2")
            self.assertGreater(model["diffs"][0].total_added, 0)

            ov_model = sp.analyze_project(
                root,
                manuscript_override="alt_draft.md",
                baseline_override="versions/literature_review_v1.md",
            )
            self.assertEqual([e.rel_path for e in ov_model["active_list"]], ["alt_draft.md"])
            self.assertEqual(ov_model["diffs"][0].prev_rel, "versions/literature_review_v1.md")

            # Invalid CLI override flags must fail with exit code 2 instead of silently falling back
            self.assertEqual(sp.main(["--root", str(root), "--manuscript", "nonexistent.md", "--out", str(Path(tmp) / "x.html")]), 2)
            self.assertEqual(sp.main(["--root", str(root), "--baseline", "nonexistent.md", "--out", str(Path(tmp) / "x.html")]), 2)
            self.assertEqual(sp.main(["--root", str(root), "--fig-dir", "nonexistent_dir", "--out", str(Path(tmp) / "x.html")]), 2)

    def test_p1_docx_multi_version_diff_tables_tracked_changes_and_comments(self) -> None:
        """P1: Pure .docx projects diff v1->v2, extract tables & tracked insertions (ignoring deletions), and surface Word comments."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docx_multi"
            root.mkdir()

            def make_docx(path: Path, body_xml: str, comments_xml: str | None = None) -> None:
                doc_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                    + body_xml
                    + "</w:body></w:document>"
                )
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr("word/document.xml", doc_xml)
                    if comments_xml:
                        zf.writestr("word/comments.xml", comments_xml)

            v1_xml = (
                '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>1 Introduction</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>' + ("Initial sandstone porosity analysis across core plugs. " * 20) + '</w:t></w:r></w:p>'
            )
            v2_xml = (
                '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>1 Introduction</w:t></w:r></w:p>'
                '<w:p><w:del><w:r><w:t>Old deleted phrase. </w:t></w:r></w:del>'
                '<w:ins><w:r><w:t>Revised calibrated </w:t></w:r></w:ins>'
                '<w:r><w:t>' + ("sandstone porosity analysis across core plugs. " * 20) + '</w:t></w:r></w:p>'
                '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Zone</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Porosity</w:t></w:r></w:p></w:tc></w:tr>'
                '<w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>12.4%</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            )
            cmt_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:comment w:id="0" w:author="Prof. Li"><w:p><w:r><w:t>请核实表1中的孔隙度误差棒口径。</w:t></w:r></w:p></w:comment>'
                "</w:comments>"
            )
            make_docx(root / "paper_v1.docx", v1_xml)
            make_docx(root / "paper_v2.docx", v2_xml, comments_xml=cmt_xml)

            model = sp.analyze_project(root)
            self.assertEqual([e.rel_path for e in model["active_list"]], ["paper_v2.docx"])
            self.assertEqual(model["diffs"][0].pair_label, "v1 → v2")
            self.assertGreater(model["diffs"][0].total_added, 0)
            all_plain = " ".join(p.plain_text for s in model["diffs"][0].sections for p in s.paragraphs)
            self.assertIn("Revised calibrated", all_plain)
            self.assertNotIn("Old deleted phrase", all_plain)
            has_table = any(p.block_kind == "table" for s in model["diffs"][0].sections for p in s.paragraphs)
            self.assertTrue(has_table)
            self.assertTrue(any("Prof. Li" in d.title for d in model["decisions"]))

    def test_p1_latex_multifile_includes_and_macro_rendering(self) -> None:
        """P1: Multi-file LaTeX expands \\input/\\include safely and rich_render handles citations, escaped pipes, and unknown macros."""
        from rich_render import render_rich_block

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tex_paper"
            write_text(
                root / "main_v2.tex",
                "\\begin{abstract}\n" + ("Compact abstract for porous flow modeling. " * 15) + "\n\\end{abstract}\n"
                "\\input{sections/intro}\n"
                "\\bibliography{refs}\n",
            )
            write_text(
                root / "sections" / "intro.tex",
                "\\section{Introduction}\n"
                + ("Fluid percolation follows \\cite{smith2024} with \\textbf{strong} scaling. " * 20)
                + "\n\\includegraphics{Fig01_Model}\n",
            )
            write_text(root / "refs.bib", "@article{smith2024, title={Flow}}\n")
            model = sp.analyze_project(root)
            self.assertEqual([e.rel_path for e in model["active_list"]], ["main_v2.tex"])
            headings = [s.heading for s in model["diffs"][0].sections]
            self.assertIn("Abstract", headings)
            self.assertIn("Introduction", headings)

        # Rich render: escaped pipe in table, LaTeX prose macros, unknown math command preserved
        bkind, tbl_html = render_rich_block("| Metric | Formula |\n|---|---|\n| Ratio | A \\| B |")
        self.assertEqual(bkind, "table")
        self.assertIn("A | B", tbl_html)
        _, math_html = render_rich_block(r"$$\bar{x} + \customop{y}$$")
        self.assertIn("overline", math_html)
        self.assertIn(r"\customop", math_html)
        _, prose_html = render_rich_block(r"As shown in \cite{doe2025}, CH4 flux is 12 m-2 s-1 with R2 = 0.96.")
        self.assertIn("[doe2025]", prose_html)
        self.assertIn("CH<sub>4</sub>", prose_html)
        self.assertIn("m<sup>-2</sup>", prose_html)
        self.assertIn("<em>R</em><sup>2</sup>", prose_html)

    def test_p1_figures_subpanels_pdf_diagnostics_and_caption_embed_precision(self) -> None:
        """P1: Subpanels stay distinct, PDF & unnumbered figures appear, missing figures flag diagnostics, and inline embed avoids false positives."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "fig_p1"
            body = (
                "# Study\n\n## Results\n\n"
                "Fig. 1 shows rapid permeability drop across micro-zones (see also Figure 2, Figs. 1, 3 and 4, and Fig. S3).\n\n"
                "Fig. 1a. SEM micrograph of pore throat geometry.\n\n"
                + ("Additional quantitative description of core samples. " * 40)
            )
            write_text(root / "manuscript_v2.md", body)
            fdir = root / "figs"
            fdir.mkdir(parents=True, exist_ok=True)
            png_stub = b"\x89PNG\r\n\x1a\n" + b"0" * 64
            (fdir / "Fig01a_SEM.png").write_bytes(png_stub)
            (fdir / "Fig01b_TIMA.png").write_bytes(png_stub + b"b")
            (fdir / "Fig03_Vector.pdf").write_bytes(b"%PDF-1.4\n%stub\n")
            (fdir / "workflow.png").write_bytes(png_stub + b"w")

            model = sp.analyze_project(root, fig_dir_override="figs")
            labels = [f.label for f in model["figures"]]
            self.assertIn("Fig. 1a", labels)
            self.assertIn("Fig. 1b", labels)
            self.assertIn("Fig. 3", labels)
            self.assertIn("workflow", labels)
            # Figure 2, Fig. 4, and Fig. S3 cited in text but missing from directory -> surfaced in diagnostics
            self.assertIn("Fig. 2", model["diagnostics"]["missing_figures"])
            self.assertIn("Fig. 4", model["diagnostics"]["missing_figures"])
            self.assertIn("Fig. S3", model["diagnostics"]["missing_figures"])

            payload = sp.build_workbench_payload(model)
            res_sec = next(s for s in payload["manuscripts"][0]["sections"] if "Results" in s["heading"])
            # First prose paragraph starting with "Fig. 1 shows..." must NOT embed figure; caption paragraph "Fig. 1a." MUST embed
            self.assertEqual(res_sec["paragraphs"][0]["embed_fig"], "")
            self.assertEqual(res_sec["paragraphs"][1]["embed_fig"], "Fig. 1a")

    def test_markdown_image_block_and_prefixed_subfigure_caption_embed(self) -> None:
        """Standalone Markdown image lines become block_kind='image' anchors and subfigure-prefixed captions also resolve."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "md_img_fig_test"
            body = (
                "# 合成测试论文\n\n## 结果\n\n"
                "![图1](../figs/Fig1_Basin_Sketch_v2.png)\n\n"
                "A—构造位置简图；B—剖面示意\n**图1** 合成盆地地质简图\n\n"
                "A—微量元素比值；B—主量元素散点\n**图2** 合成地球化学判别图解\n\n"
                + ("补充合成实验数据段落，用于满足正文长度阈值要求。" * 35)
            )
            write_text(root / "01_draft" / "manuscript_v2.md", body)
            fdir = root / "figs"
            fdir.mkdir(parents=True, exist_ok=True)
            png_stub = b"\x89PNG\r\n\x1a\n" + b"0" * 64
            (fdir / "Fig1_Basin_Sketch_v2.png").write_bytes(png_stub)
            (fdir / "Fig2_Geochem_Plot.png").write_bytes(png_stub + b"2")

            model = sp.analyze_project(root, fig_dir_override="figs")
            payload = sp.build_workbench_payload(model)
            res_sec = next(s for s in payload["manuscripts"][0]["sections"] if "结果" in s["heading"])
            p0, p1, p2 = res_sec["paragraphs"][0], res_sec["paragraphs"][1], res_sec["paragraphs"][2]

            # Fig. 1 attaches directly to the standalone Markdown image block (no duplicate on caption p1)
            self.assertEqual(p0["block_kind"], "image")
            self.assertEqual(p0["embed_fig"], "Fig. 1")
            self.assertEqual(p1["embed_fig"], "")
            # Fig. 2 has no Markdown image line, so its subfigure-prefixed caption ("A—... 图2 ...") resolves cleanly
            self.assertEqual(p2["block_kind"], "text")
            self.assertEqual(p2["embed_fig"], "Fig. 2")

    def test_p1_live_asset_route_and_share_mode_sanitization(self) -> None:
        """P1: Live server serves allowlisted /api/asset without base64 bloat, and --share strips local paths & archive cmds."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "asset_share_repo"
            body = "# Study\n\n## Abstract\n\n" + ("See Fig. 1 for trends. " * 40)
            write_text(root / "manuscript_v1.md", body)
            write_text(root / "manuscript_v2.md", body.replace("trends", "sharp trends", 1))
            write_text(root / "manuscript_v0.md", body)
            figs_dir = root / "figs"
            figs_dir.mkdir(parents=True, exist_ok=True)
            (figs_dir / "Fig01_Plot.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 128)

            # 1. Share mode sanitization
            model = sp.analyze_project(root)
            share_payload = sp.build_workbench_payload(model, share_mode=True)
            self.assertTrue(share_payload["share_mode"])
            self.assertEqual(share_payload["archive_cmd"], "")
            self.assertEqual(share_payload["archives"], [])
            self.assertTrue(all(f["abs_path"] == "" for f in share_payload["active_files"]))
            self.assertEqual(len(share_payload["manuscripts"][0]["compare_baselines"]), 1)

            # 2. Live server /api/asset on-demand route
            inbox = Path(tmp) / "inbox" / "comments.json"
            tpl = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"
            state = ls.LiveWorkbenchState(
                root=root,
                inbox_path=inbox,
                skip_dirs=sp.SKIP_DIRS,
                analyze_fn=sp.analyze_project,
                payload_fn=sp.build_workbench_payload,
                template_path=tpl,
                diff_fn=sp.compute_arbitrary_diff_payload,
            )
            state.asset_fn = sp.render_asset_bytes
            server = ls.create_live_server(state, port=0)
            port = server.server_port
            th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            th.start()
            base_url = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(f"{base_url}/api/state", timeout=3) as resp:
                    st = json.loads(resp.read().decode("utf-8"))
                fig0 = st["figures"][0]
                self.assertTrue(fig0["full_src"].startswith("/api/asset?id="))
                with urllib.request.urlopen(f"{base_url}{fig0['full_src']}", timeout=3) as resp_img:
                    self.assertEqual(resp_img.status, 200)
                    etag_val = resp_img.headers.get("ETag")
                    self.assertTrue(etag_val)
                    self.assertGreater(len(resp_img.read()), 10)
                # ETag conditional request short-circuits to 304
                req_304 = urllib.request.Request(
                    f"{base_url}{fig0['full_src']}",
                    headers={"If-None-Match": etag_val or ""},
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_304:
                    urllib.request.urlopen(req_304, timeout=3)
                self.assertEqual(ctx_304.exception.code, 304)
                with self.assertRaises(urllib.error.HTTPError) as ctx_404:
                    urllib.request.urlopen(f"{base_url}/api/asset?id=nonexistent", timeout=3)
                self.assertEqual(ctx_404.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()
                th.join(timeout=2)

    def test_p2_synthetic_fixture_end_to_end_and_release_zip_allowlist(self) -> None:
        """P2: Bundled fixtures/synthetic-paper works E2E (normal + share) and build_skill_zip enforces clean allowlist."""
        import build_skill_zip as bsz

        repo_root = Path(__file__).resolve().parents[2]
        fixture_dir = repo_root / "fixtures" / "synthetic-paper"
        self.assertTrue(fixture_dir.is_dir())

        model = sp.analyze_project(fixture_dir)
        self.assertEqual(model["version_tag"], "v3")
        self.assertEqual(len(model["active_list"]), 2)
        self.assertEqual(len(model["figures"]), 2)
        self.assertTrue(all(len(f.versions) >= 1 for f in model["figures"]))
        self.assertEqual(model["diagnostics"]["missing_figures"], [])
        self.assertGreaterEqual(len(model["archives"]), 2)

        summary = sp.serialize_summary(model)
        self.assertEqual(summary["schema"], "scientific-project-viewer.summary.v1")
        self.assertEqual(summary["diagnostics"], model["diagnostics"])
        self.assertIn("archives", summary)
        self.assertNotIn("archive_candidates", summary)

        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            summary_json = output_root / "summary.json"
            summary_html = output_root / "summary.html"
            self.assertEqual(
                sp.main(["--root", str(fixture_dir), "--out", str(summary_html), "--json", str(summary_json)]),
                0,
            )
            emitted_summary = json.loads(summary_json.read_text(encoding="utf-8"))
            self.assertEqual(emitted_summary["schema"], "scientific-project-viewer.summary.v1")
            self.assertIn("diagnostics", emitted_summary)

            share_json = output_root / "share.json"
            share_html = output_root / "share.html"
            self.assertEqual(
                sp.main(["--root", str(fixture_dir), "--share", "--out", str(share_html), "--json", str(share_json)]),
                0,
            )
            emitted_share = json.loads(share_json.read_text(encoding="utf-8"))
            self.assertEqual(emitted_share["schema"], "scientific-project-viewer.summary.v1")
            self.assertTrue(emitted_share["share_mode"])
            self.assertEqual(
                set(emitted_share),
                {
                    "schema",
                    "project_id",
                    "project_name",
                    "venue",
                    "version_tag",
                    "share_mode",
                    "active_manuscripts",
                    "figures",
                    "diffs",
                },
            )

        html_share = sp.render_html_document(model, share_mode=True)
        self.assertIn("fig-curtain-range", html_share)
        self.assertIn("reader-search", html_share)
        self.assertIn("chk-export-pending", html_share)
        self.assertIn('"share_mode": true', html_share)

        # Share mode strict allowlist: strips internal timeline, settled, guards, decisions, comment_results, figure history & section reasons
        share_payload = sp.build_workbench_payload(model, share_mode=True)
        self.assertEqual(share_payload["timeline"], [])
        self.assertEqual(share_payload["settled"], [])
        self.assertEqual(share_payload["guards"], [])
        self.assertEqual(share_payload["decisions"], [])
        self.assertEqual(share_payload["comment_results"], {})
        self.assertTrue(all(f["history"] == [] and f["versions"] == [] for f in share_payload["figures"]))
        self.assertTrue(all(s["reasons"] == [] for m in share_payload["manuscripts"] for s in m["sections"]))

        # Standalone --baseline on EN v1 must NOT cross-pair with ZH v3
        bl_model = sp.analyze_project(fixture_dir, baseline_override="01_主稿/manuscript_v1.md")
        diff_by_lang = {d.lang: d for d in bl_model["diffs"]}
        self.assertEqual(diff_by_lang["en"].prev_rel, "01_主稿/manuscript_v1.md")
        self.assertEqual(diff_by_lang["zh"].prev_rel, "01_主稿/manuscript_v2_zh.md")

        with tempfile.TemporaryDirectory() as tmp:
            zp = bsz.build_zip("1.1.0-test", out_path=Path(tmp) / "test_release.zip")
            with zipfile.ZipFile(zp, "r") as zf:
                names = zf.namelist()
            self.assertTrue(any(n.endswith("templates/workbench.html") for n in names))
            self.assertTrue(any(n.endswith("scripts/build_skill_zip.py") for n in names))
            self.assertIn("scientific-project-viewer/scripts/launcher.pyw", names)
            self.assertIn("scientific-project-viewer/scripts/read_comments.py", names)
            self.assertIn("scientific-project-viewer/scripts/tests/test_read_comments.py", names)
            self.assertTrue(any(n.endswith("scripts/measurement_changes.py") for n in names))
            self.assertTrue(any(n.endswith("scripts/paperdiff_omml.py") for n in names))
            self.assertTrue(any(n.endswith("scripts/PAPERDIFF_LICENSE.txt") for n in names))
            self.assertIn("scientific-project-viewer/scripts/mathtype_ole.py", names)
            self.assertIn("scientific-project-viewer/scripts/tests/test_mathtype_ole.py", names)
            self.assertIn("scientific-project-viewer/LICENSE", names)
            self.assertIn("scientific-project-viewer/CLI_JSON.md", names)
            self.assertTrue(any("fixtures/synthetic-paper/" in n for n in names))
            self.assertFalse(any("report.html" in n for n in names))
            self.assertFalse(any("local-preview" in n for n in names))

    def test_p2_inline_comment_marks_figure_popover_and_table_row_annotations(self) -> None:
        """P2: Workbench HTML ships inline quote highlights, figure hover popover, inline figure & table row comment hooks."""
        repo_root = Path(__file__).resolve().parents[2]
        fixture_dir = repo_root / "fixtures" / "synthetic-paper"
        model = sp.analyze_project(fixture_dir)
        html = sp.render_html_document(model)
        for marker in (
            "cmt-mark",
            "applyCommentHighlights",
            "highlightQuoteInScope",
            "highlightTableRowInScope",
            "decorateFigureRefs",
            'id="fig-popover"',
            "data-open-fig-cmt",
            "tbl-annotate-bar",
            "openFigureDraftInReview",
            "read-progress-fill",
            "updateScrollSpyAndProgress",
            "btn-cmt-sec-only",
            "btn-cmt-hide-applied",
            "PREFS_KEY",
            "data-font-step",
            "buildTableIndex",
            "buildRefIndex",
            "showTablePopover",
            "showCitePopover",
            "openZoomLightbox",
            "stepZoomFigure",
        ):
            self.assertIn(marker, html)

    def test_references_and_bullet_lists_split_per_entry_for_clean_diff(self) -> None:
        """Consecutive bullet/reference lines without blank lines split into individual paragraphs for per-entry diff & comments."""
        md_v1 = (
            "## References\n\n"
            "- Aitchison, J., 1986. Compositional Data. Chapman and Hall.\n"
            "- Dahlkamp, F.J., 2009. Uranium Deposits of the World: Asia. Springer.\n"
            "- Mudd, G.M., 2001. Critical review of acid ISR. Environmental Geology 41, 404–416.\n"
        )
        md_v2 = (
            "## References\n\n"
            "- Aitchison, J., 1986. Compositional Data. Chapman and Hall.\n"
            "- Fan, Y.Q., Song, H., 2024. Uranium dissemination. JMP 44, 91–100.\n"
            "- Mudd, G.M., 2001. Critical review of acid ISR. Environmental Geology 41, 404–416.\n"
        )
        secs1 = sp.split_into_sections(md_v1)
        secs2 = sp.split_into_sections(md_v2)
        self.assertEqual(len(secs1[0][1]), 3)
        self.assertEqual(len(secs2[0][1]), 3)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ref_split"
            body = "# Paper\n\n## 1. Introduction\n\n" + ("Sandstone pore network study. " * 25) + "\n\n"
            write_text(root / "manuscript_v1.md", body + md_v1)
            write_text(root / "manuscript_v2.md", body + md_v2)
            model = sp.analyze_project(root)
            ref_sec = [s for s in model["diffs"][0].sections if "Reference" in s.heading][0]
            equal_cnt = sum(1 for p in ref_sec.paragraphs if p.kind == "equal")
            self.assertEqual(equal_cnt, 2)

    def test_v111_p0_share_leak_cli_guards_and_no_premature_mkdir(self) -> None:
        """v1.1.1 P0: --share hides internal timeline titles & companions; CLI rejects --share --serve & --out==--json; default paths don't mkdir."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "share_guard_repo"
            body = "# Study\n\n## 1. Introduction\n\n" + ("Pore scale modeling of flow paths. " * 25)
            write_text(root / "manuscript_v1.md", body)
            write_text(root / "manuscript_v2.md", body.replace("Pore scale", "Multi-scale", 1))
            write_text(root / "01_主稿" / "cover_letter.md", "Dear Editor, confidential submission notes.")
            write_text(
                root / "WRITING_LOG.md",
                "## 2026-12-01 (v1)\n- **SECRET_INTERNAL_TITLE_XYZ**\n- Summary of internal review\n",
            )
            model = sp.analyze_project(root)
            share_payload = sp.build_workbench_payload(model, share_mode=True)
            self.assertEqual(share_payload["companions"], [])
            share_json = json.dumps(share_payload, ensure_ascii=False)
            self.assertNotIn("SECRET_INTERNAL_TITLE_XYZ", share_json)

            # --share --json writes sanitized JSON
            out_html = Path(tmp) / "share.html"
            out_json = Path(tmp) / "share.json"
            rc = sp.main(["--root", str(root), "--share", "--out", str(out_html), "--json", str(out_json)])
            self.assertEqual(rc, 0)
            loaded_json = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertTrue(loaded_json["share_mode"])
            self.assertNotIn("companions", loaded_json)
            self.assertNotIn("archives", loaded_json)
            self.assertNotIn("timeline_count", loaded_json)
            self.assertNotIn("SECRET_INTERNAL_TITLE_XYZ", out_json.read_text(encoding="utf-8"))

            # --share --serve rejected with exit code 2
            self.assertEqual(sp.main(["--root", str(root), "--share", "--serve"]), 2)
            # --out == --json rejected with exit code 2
            same_path = Path(tmp) / "same.out"
            self.assertEqual(sp.main(["--root", str(root), "--out", str(same_path), "--json", str(same_path)]), 2)

            # default_output_path / default_inbox_path do NOT prematurely mkdir before caller validates
            fake_root = Path(tmp) / "uncreated_proj"
            out_p = sp.default_output_path(fake_root)
            inb_p = ls.default_inbox_path(fake_root)
            self.assertFalse(sp.is_path_within(out_p, fake_root))
            self.assertFalse(sp.is_path_within(inb_p, fake_root))
            self.assertFalse(fake_root.exists())

    def test_default_html_keeps_same_named_projects_separate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first = base / "first" / "paper"
            second = base / "second" / "paper"
            write_text(first / "manuscript_v1.md", "# First project\n\nFirst manuscript.\n")
            write_text(second / "manuscript_v1.md", "# Second project\n\nSecond manuscript.\n")
            with patch.object(sp.tempfile, "gettempdir", return_value=tmp), patch.object(sp.webbrowser, "open") as launch:
                self.assertEqual(sp.main(["--root", str(first), "--open"]), 0)
                first_out = sp.default_output_path(first)
                first_page = first_out.read_bytes()
                self.assertEqual(sp.main(["--root", str(second), "--open"]), 0)
                second_out = sp.default_output_path(second)
            self.assertNotEqual(first_out, second_out)
            self.assertEqual(first_out.read_bytes(), first_page)
            self.assertNotEqual(second_out.read_bytes(), first_page)
            self.assertEqual([call.args[0] for call in launch.call_args_list], [first_out.as_uri(), second_out.as_uri()])
            for project in (first, second):
                self.assertEqual(list(project.iterdir()), [project / "manuscript_v1.md"])

    def test_v111_p0_title_edit_empty_parent_heading_and_fence_safety(self) -> None:
        """v1.1.1 P0: Preserves paper title edits & empty parent headings; restricts 英文摘要 relabeling; ignores headings inside code fences."""
        md_v1 = (
            "# Original Paper Title\n\n"
            "## 4. Discussion\n\n"
            "### 4.1 Pore Controls\n\n"
            "Porosity controls permeability.\n\n"
            "```markdown\n"
            "---\n"
            "# Not a Heading Inside Fence\n"
            "```\n\n"
            "# Appendix Notes\n\n"
            "Extra analytical parameters.\n"
        )
        md_v2 = md_v1.replace("# Original Paper Title", "# Revised Paper Title", 1)
        secs1 = sp.split_into_sections(md_v1)
        secs2 = sp.split_into_sections(md_v2)
        headings1 = [h for h, _ in secs1]
        headings2 = [h for h, _ in secs2]
        self.assertIn("Original Paper Title", headings1)
        self.assertIn("Revised Paper Title", headings2)
        self.assertIn("4. Discussion", headings1)
        self.assertIn("4.1 Pore Controls", headings1)
        self.assertNotIn("Not a Heading Inside Fence", headings1)
        # English paper without Chinese abstract must NOT relabel second H1 to 英文摘要
        self.assertIn("Appendix Notes", headings1)
        self.assertNotIn("英文摘要", headings1)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "title_diff_repo"
            pad = "\n\n## Abstract\n\n" + ("Additional sandstone core analysis text across geological formations. " * 30)
            write_text(root / "paper_v1.md", md_v1 + pad)
            write_text(root / "paper_v2.md", md_v2 + pad)
            model = sp.analyze_project(root)
            self.assertTrue(model["diffs"])
            self.assertTrue(any(s.heading == "Revised Paper Title" and s.has_changes for s in model["diffs"][0].sections))

    def test_v111_p0_unreadable_manuscript_strict_ledger_and_latex_dep_protection(self) -> None:
        """v1.1.1 P0: Read failures log warnings instead of fake deletes; missing resolution skipped; LaTeX \\input subfiles never archived."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p0_guards"
            write_text(
                root / "main_v2.tex",
                "\\begin{abstract}\n" + ("Compact abstract for flow study. " * 15) + "\n\\end{abstract}\n"
                "\\input{sections/methods_backup}\n",
            )
            write_text(
                root / "sections" / "methods_backup.tex",
                "\\section{Methods}\n" + ("Detailed experimental setup description. " * 20) + "\n",
            )
            # Ledger with missing resolution on comment_result
            write_text(
                root / "outputs" / "revision_ledger.jsonl",
                '{"event_id":"e1","event_type":"comment_result","date":"2026-12-10","comment_id":"cmt-bad","why":"missing res"}\n'
                '{"event_id":"e2","event_type":"comment_result","date":"2026-12-10","comment_id":"cmt-ok","resolution":"partial","why":"valid"}\n',
            )
            model = sp.analyze_project(root)
            arch_rels = {a.rel_path for a in model["archives"]}
            self.assertNotIn("sections/methods_backup.tex", arch_rels)
            c_res = model["history"]["comment_results"]
            self.assertNotIn("cmt-bad", c_res)
            self.assertEqual(c_res["cmt-ok"]["resolution"], "partial")
            self.assertGreaterEqual(model["history"]["ledger_invalid_lines"], 1)
            self.assertTrue(model["diagnostics"]["ledger_warnings"])

            # Unreadable manuscript (None) must NOT produce fake deletions
            root2 = Path(tmp) / "unreadable_repo"
            body = "# Study\n\n## Abstract\n\n" + ("Sandstone porosity measurements across samples. " * 30)
            write_text(root2 / "paper_v1.md", body)
            write_text(root2 / "paper_v2.md", body + "\n\nMore text.")
            orig_read = sp.read_manuscript_text
            try:
                def _fake_read(r_dir, f_path, *args, **kwargs):
                    if f_path.name == "paper_v2.md":
                        return None
                    return orig_read(r_dir, f_path, *args, **kwargs)

                sp.read_manuscript_text = _fake_read
                m2 = sp.analyze_project(root2, manuscript_override="paper_v2.md", baseline_override="paper_v1.md")
                self.assertTrue(m2["diffs"])
                self.assertEqual(m2["diffs"][0].total_deleted, 0)
                self.assertTrue(m2["diagnostics"]["read_warnings"])
            finally:
                sp.read_manuscript_text = orig_read

    def test_v111_p1_figures_baseline_rich_render_omml_and_inbox_mismatch(self) -> None:
        """v1.1.1 P1: Filename substrings temp/old not excluded; strict empty --fig-dir; subpanel missing check; --baseline overrides dirty git; rich_render & OMML; inbox project_id 409."""
        from rich_render import render_rich_block

        # 1. rich_render: extra table column + unary macro subscript
        _, tbl_html = render_rich_block("| A | B |\n|---|---|\n| 1 | 2 | 3 |")
        self.assertIn(">3</td>", tbl_html)
        _, sub_html = render_rich_block(r"Value $x_\text{N}$ and $y_\mathrm{max}$")
        self.assertIn("<sub>", sub_html)
        self.assertIn("N</span></sub>", sub_html)
        self.assertIn("max</span></sub>", sub_html)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "p1_checks"
            root.mkdir()
            # Git dirty working tree with explicit --baseline override
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "T"], cwd=root, check=True)
            base_body = "# Study\n\n## Abstract\n\n" + ("Core sample evaluation across sandstone formations. " * 30) + "\n\n## Results\n\nSee Fig. 1, Fig. 2, Fig. 3a and Fig. 3b.\n"
            write_text(root / "paper_v1.md", base_body)
            write_text(root / "paper_v2.md", base_body.replace("evaluation", "updated evaluation", 1))
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)
            # Make working tree dirty
            write_text(root / "paper_v2.md", base_body.replace("evaluation", "dirty working tree evaluation", 1))

            figs = root / "figs"
            figs.mkdir()
            png_stub = b"\x89PNG\r\n\x1a\n" + b"0" * 64
            (figs / "Fig01_Temperature.png").write_bytes(png_stub)
            (figs / "Fig02_Gold.png").write_bytes(png_stub + b"g")
            (figs / "Fig03a_SEM.png").write_bytes(png_stub + b"a")
            (figs / "_tmp").mkdir()
            (figs / "_tmp" / "Fig99_Scratch.png").write_bytes(png_stub + b"s")
            (figs / "fig01_source_assets").mkdir()
            (figs / "fig01_source_assets" / "raw_core.png").write_bytes(png_stub + b"r")
            (figs / "导师参考PDF_2026").mkdir()
            (figs / "导师参考PDF_2026" / "ref_fig.png").write_bytes(png_stub + b"c")
            (root / "empty_figs").mkdir()

            model = sp.analyze_project(root, baseline_override="paper_v1.md")
            # Explicit --baseline must override dirty git diff
            self.assertEqual(model["diffs"][0].source_kind, "version")
            self.assertEqual(model["diffs"][0].prev_rel, "paper_v1.md")
            labels = [f.label for f in model["figures"]]
            self.assertIn("Fig. 1", labels)
            self.assertIn("Fig. 2", labels)
            self.assertIn("Fig. 3a", labels)
            self.assertNotIn("Fig. 99", labels)
            self.assertNotIn("raw_core", labels)
            self.assertNotIn("ref_fig", labels)
            self.assertIn("Fig. 3b", model["diagnostics"]["missing_figures"])

            # Empty explicit --fig-dir must NOT fall back to scanning root/figs
            m_empty = sp.analyze_project(root, fig_dir_override="empty_figs")
            self.assertEqual(m_empty["figures"], [])

            # DOCX OMML math extraction
            docx_path = root / "eq_test.docx"
            omml_doc = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><w:body>'
                '<w:p><w:r><w:t>Formula: </w:t></w:r>'
                '<m:oMath><m:r><m:t>E=mc^2</m:t></m:r></m:oMath></w:p>'
                "</w:body></w:document>"
            )
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", omml_doc)
            extracted = sp.read_manuscript_text(root, docx_path) or ""
            self.assertIn("E=mc^2", extracted)

            # Live server inbox project_id mismatch returns 409 and never clobbers
            inbox = Path(tmp) / "other_inbox.json"
            write_text(inbox, json.dumps({"project_id": "other-project-999", "revision": 3, "comments": []}))
            tpl = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"
            st = ls.LiveWorkbenchState(
                root=root,
                inbox_path=inbox,
                skip_dirs=sp.SKIP_DIRS,
                analyze_fn=sp.analyze_project,
                payload_fn=sp.build_workbench_payload,
                template_path=tpl,
            )
            server = ls.create_live_server(st, port=0)
            th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
            th.start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx_get:
                    urllib.request.urlopen(f"{base_url}/api/comments")
                self.assertEqual(ctx_get.exception.code, 409)
            finally:
                server.shutdown()
                server.server_close()
                th.join(timeout=2)

    def test_v111_frontend_js_logic_via_node(self) -> None:
        """v1.1.1 Frontend JS logic verified in Node VM: 3-way merge, applied follow-up ID, ref indexing, fig normalization, DOI linkify."""
        import re
        import shutil
        if not shutil.which("node"):
            self.skipTest("node not available on PATH")

        tpl = Path(__file__).resolve().parents[2] / "templates" / "workbench.html"
        html = tpl.read_text(encoding="utf-8")
        m = re.search(r"<script>(.*)</script>", html, re.S)
        self.assertIsNotNone(m)
        js_src = m.group(1)

        # Extract standalone pure helper functions + test saveEditedComment/getExportableComments behavior
        harness = r"""
const assert = require('assert');
const vm = require('vm');
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
function extractFn(name) {
  const re = new RegExp('^      function ' + name + '\\([\\s\\S]*?^      \\}', 'm');
  const match = src.match(re);
  if (!match) throw new Error('Missing function ' + name);
  return match[0];
}
const code = [
  'var DATA = { manuscripts: [{ curr_rel: "v2.md" }], comment_results: { "c-app": { resolution: "applied" } } };',
  'var state = { comments: [], deletedCommentIds: {}, exportPendingOnly: true, editingCommentId: "", editingIntent: "", view: "none" };',
  'var window = {};',
  'function saveComments() {}',
  'function renderOutline() {} function renderPaperStream() {} function renderInspector() {} function renderFiguresView() {}',
  'function alert(msg) { global.__lastAlert = msg; }',
  extractFn('esc'),
  src.match(/var scopeNames = \{[\s\S]*?\};/)[0],
  extractFn('sectionNumber'),
  extractFn('isFront'),
  extractFn('peerSection'),
  extractFn('switchReadingLanguage'),
  extractFn('makeTarget'),
  extractFn('scopeLabel'),
  extractFn('pointLabel'),
  extractFn('inScope'),
  extractFn('sanitizeComment'),
  extractFn('generateCommentId'),
  extractFn('commentMatchesCurrentProject'),
  extractFn('isLegacyComment'),
  extractFn('inactiveCount'),
  extractFn('mergeCommentsThreeWay'),
  extractFn('normalizeFigRefLabel'),
  extractFn('buildRefIndex'),
  extractFn('numericCiteKeys'),
  extractFn('linkifyRefText'),
  extractFn('pendingComment'),
  extractFn('getExportableComments'),
  extractFn('saveEditedComment'),
  extractFn('beginScope'),
  extractFn('newComment'),
  extractFn('saveReviewDraft'),
  extractFn('finishReviewSave'),
  extractFn('failReviewSave'),
  extractFn('clearReviewDraft'),
  extractFn('rememberDraft'),
  extractFn('draftCommitted'),
  extractFn('buildExportJson'),
].join('\n');
const ctx = { console, Math, Date, Object, Array, String, Number, RegExp, global: {} };
vm.createContext(ctx);
vm.runInContext(code, ctx);

const zh = {id:"cn",heading:"4.1 讨论",key:"4.1"};
const en = {id:"en",heading:"4.1 Discussion",key:"4.1"};
const srcMs = {sections:[zh],curr_rel:"v2.md"};
const sibling = {id:"cn2",heading:"4.2 讨论",key:"4.2"};
assert.ok(ctx.inScope({section_id:zh.id},sibling,srcMs,true));
assert.ok(!ctx.inScope({section_id:zh.id},sibling,srcMs,false));
assert.strictEqual(ctx.peerSection(zh,srcMs,{sections:[{heading:"3 Intro"},en]}),en);
assert.strictEqual(ctx.peerSection(zh,srcMs,{sections:[en,en]}),null);
assert.strictEqual(ctx.peerSection(zh,srcMs,{sections:[{heading:"4.10 Discussion"}]}),null);

// The reader has scrolled ahead of the outline. Trust the visible row, not the old active id.
const row = (top,height) => ({dataset:{targetIdx:"4"},getBoundingClientRect:()=>({top,height})});
const oldBlock = {dataset:{secBlock:zh.id},getBoundingClientRect:()=>({top:-400}),
                  querySelectorAll:()=>[row(10,200)]};
ctx.readerScrollEl = {scrollTop:1200,scrollHeight:4500,clientHeight:700,
                      getBoundingClientRect:()=>({top:0}),querySelectorAll:()=>[oldBlock]};
ctx.state.lang = "zh";
ctx.state.activeSectionId = "wrong";
ctx.currentMs = () => ctx.state.lang === "zh" ? {...srcMs,lang:"zh"} : {sections:[en],lang:"en"};
ctx.document = {getElementById:id => {
  assert.strictEqual(id,"block-en");
  return {querySelectorAll:()=>[row(300,400)]};
}};
ctx.renderReaderBar = ctx.savePrefs = () => {};
ctx.switchReadingLanguage("en",false);
assert.strictEqual(ctx.state.activeSectionId,en.id);
assert.strictEqual(ctx.readerScrollEl.scrollTop,1590);
const snippets = [3,21].map(i => ({section_id:"cn",section_heading:zh.heading,para_index:0,
  quote:"same",prefix:"before",suffix:"after",char_start:i,char_end:i+4}));
const joint = ctx.sanitizeComment({target_type:"linked",body:"compare",comment_id:"joint",points:snippets});
assert.strictEqual(joint.points[1].char_start,21);
assert.strictEqual(joint.points[0].prefix,"before");
assert.strictEqual(ctx.scopeLabel(joint),"关联选句 · 2 处");
for (const kind of ["heading","title","section","document"]) {
  const item = ctx.sanitizeComment({...ctx.makeTarget(srcMs,zh,kind),body:"check",comment_id:"c"});
  assert.strictEqual(item.target_type,kind);
  assert.ok(!("para_index" in item));
  assert.ok(!ctx.scopeLabel(item).includes("第 1 段"));
}

// 1. normalizeFigRefLabel
assert.strictEqual(ctx.normalizeFigRefLabel('附图3'), 'Fig. S3');
assert.strictEqual(ctx.normalizeFigRefLabel('Fig. 1a'), 'Fig. 1a');
assert.strictEqual(ctx.normalizeFigRefLabel('Supplementary Fig. 2b'), 'Fig. S2b');
assert.strictEqual(ctx.normalizeFigRefLabel('Fig. 1a-c'), 'Fig. 1');
assert.strictEqual(ctx.normalizeFigRefLabel('图3.1'), 'Fig. 3.1');
assert.strictEqual(ctx.normalizeFigRefLabel('Fig. 2.3b'), 'Fig. 2.3b');
assert.strictEqual(ctx.normalizeFigRefLabel('Fig. 2.3 Map of study area'), 'Fig. 2.3');
assert.strictEqual(ctx.normalizeFigRefLabel('附图02.0b'), 'Fig. S2.0b');

// 2. mergeCommentsThreeWay must NOT resurrect comment deleted on another tab
const cConfirmed = { comment_id: 'c1', target_type: 'paragraph', body: 'old', created_at: '2026-01-01T00:00:00Z' };
const cLocalNew = { comment_id: 'c2', target_type: 'paragraph', body: 'new', created_at: '2026-01-02T00:00:00Z' };
const merged = ctx.mergeCommentsThreeWay([], [cConfirmed, cLocalNew], {}, { c1: '2026-01-01T00:00:00Z' });
assert.deepStrictEqual(merged.map(x => x.comment_id), ['c2']);

// 3. saveEditedComment on applied creates new follow-up with parent_comment_id; getExportableComments excludes legacy
ctx.state.comments = [
  { comment_id: 'c-app', target_type: 'paragraph', file: 'v2.md', body: 'done', created_at: '2026-01-01T00:00:00Z' },
  { comment_id: 'c-old-ver', target_type: 'paragraph', file: 'v1.md', body: 'legacy', created_at: '2026-01-01T00:00:00Z' },
];
assert.strictEqual(ctx.isLegacyComment(ctx.state.comments[1]), true);
assert.strictEqual(ctx.inactiveCount(), 1);
for (const [resolution, expected] of [['applied',false], ['rejected',false], ['needs_confirm',false], ['partial',true]]) {
  ctx.DATA.comment_results['receipt-test'] = {resolution};
  assert.strictEqual(ctx.pendingComment({comment_id:'receipt-test'}), expected);
}
ctx.DATA.comment_results['c-old-ver'] = {resolution:'applied'};
assert.strictEqual(ctx.inactiveCount(), 0);
ctx.DATA.figures = [{label:'Fig. 1',rel_path:'new.png'}];
assert.strictEqual(ctx.commentMatchesCurrentProject({target_type:'figure',figure:'Fig. 1',file:'old.png'}), false);
assert.strictEqual(ctx.commentMatchesCurrentProject({target_type:'figure',figure:'Fig. 1',file:'new.png'}), true);
assert.strictEqual(ctx.saveEditedComment('c-app', 'please refine further', '改口径'), true);
assert.strictEqual(ctx.state.comments.length, 3);
const follow = ctx.state.comments[2];
assert.notStrictEqual(follow.comment_id, 'c-app');
assert.strictEqual(follow.parent_comment_id, 'c-app');
const exp = ctx.getExportableComments();
assert.deepStrictEqual(exp.map(x => x.comment_id), [follow.comment_id]);

// 4. buildRefIndex: EN multi-entry + ZH + numbered
const refIdx = ctx.buildRefIndex({
  sections: [{
    id: 's-ref', key: 'references', heading: 'References',
    paragraphs: [
      { idx: 0, kind: 'equal', plain: '[1] Smith, J., 2024. Paper A. Journal 1.' },
      { idx: 1, kind: 'equal', plain: 'Smith, K., 2024. Paper B. Journal 2.' },
      { idx: 2, kind: 'equal', plain: '张三, 李四, 2023. 砂岩孔隙演化. 地质学报.' },
    ]
  }]
});
assert.strictEqual(refIdx['num|1'].length, 1);
assert.strictEqual(ctx.numericCiteKeys('1, 3–5, 3，8').join(','), 'num|1,num|3,num|4,num|5,num|8');
assert.strictEqual(ctx.numericCiteKeys('2-4；6').join(','), 'num|2,num|3,num|4,num|6');
for (const bad of ['0','5–2','1-9999','1,,2']) assert.strictEqual(ctx.numericCiteKeys(bad).length, 0);
assert.strictEqual(refIdx['smith|2024'].length, 2);
assert.strictEqual(refIdx['张三|2023'].length, 1);

// 5. linkifyRefText keeps trailing period outside href
const linked = ctx.linkifyRefText('See https://doi.org/10.1000/xyz.');
assert.ok(linked.includes('href="https://doi.org/10.1000/xyz"'));
assert.ok(linked.endsWith('</a>.'));

// A failed save must never replace the draft or create an in-memory duplicate.
ctx.state.view = "review";
ctx.drafts = new Map();
ctx.persistDrafts = () => {};
ctx.exportAnchor = c => c;
ctx.rememberDraft("review","review",{target_type:"paragraph",quote:"old"},"unfinished","verify");
const tempDraft = ctx.drafts.get("review");
assert.strictEqual(tempDraft.body,"unfinished");
assert.ok(!ctx.buildExportJson(true).includes("unfinished"));
assert.ok(!ctx.buildExportJson(false).includes("unfinished"));
assert.ok(!ctx.draftCommitted(tempDraft,[{...tempDraft,body:"other"}]));
assert.ok(ctx.draftCommitted(tempDraft,[tempDraft]));
ctx.drafts.clear();
ctx.state.railOpen = true;
ctx.state.comments = [];
ctx.state.draftBody = "Long comment ".repeat(400).trim();
ctx.state.draftIntent = "重写";
ctx.state.draftTarget = {target_type:"paragraph",quote:"original",para_index:2};
ctx.document = {getElementById:()=>({focus(){}}),querySelector:()=>({scrollIntoView(){}})};
ctx.draftNotice = ctx.updateCommentCount = ctx.forgetDraft = ctx.saveStatus = ctx.countForBackup = () => {};
ctx.LIVE = null;
ctx.STORAGE_KEY = "test";
ctx.window.localStorage = {setItem(){throw Error("full")}};
const nextTarget = {target_type:"paragraph",quote:"next",para_index:9};
ctx.beginScope(nextTarget);
assert.strictEqual(ctx.state.draftTarget.quote,"original");
assert.ok(ctx.state.draftBody.length > 5000);
assert.strictEqual(ctx.state.comments.length,0);
const draftId = ctx.state.draftId;
let stored;
ctx.window.localStorage.setItem = (_,data)=>{stored=JSON.parse(data);};
ctx.beginScope(nextTarget);
assert.strictEqual(stored.length,1);
assert.strictEqual(stored[0].comment_id,draftId);
assert.strictEqual(stored[0].quote,"original");
assert.strictEqual(stored[0].intent,"重写");
assert.strictEqual(ctx.state.draftTarget,nextTarget);
assert.strictEqual(ctx.state.draftBody,"");
ctx.state.draftBody = "  ";
ctx.beginScope(nextTarget);
assert.strictEqual(ctx.state.comments.length,1);
ctx.state.draftBody = "x".repeat(16001);
ctx.beginScope({target_type:"document"});
assert.strictEqual(ctx.state.draftTarget,nextTarget);
assert.strictEqual(ctx.state.draftBody.length,16001);
console.log('NODE_JS_LOGIC_OK');
"""
        with tempfile.TemporaryDirectory() as tmp:
            js_file = Path(tmp) / "wb.js"
            test_file = Path(tmp) / "test_harness.js"
            js_file.write_text(js_src, encoding="utf-8")
            test_file.write_text(harness, encoding="utf-8")
            res = subprocess.run(["node", str(test_file), str(js_file)], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, f"Node test failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
            self.assertIn("NODE_JS_LOGIC_OK", res.stdout)

    def test_docx_style_levels_and_section_hierarchy(self):
        """Word styles.xml outlineLvl and inherited heading styles map cleanly to levels 1..4, ignoring TOC styles."""
        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:style w:type="paragraph" w:styleId="ChapterH1">'
            '  <w:name w:val="Custom Chap"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr>'
            '</w:style>'
            '<w:style w:type="paragraph" w:styleId="SecH2">'
            '  <w:name w:val="标题 2"/>'
            '</w:style>'
            '<w:style w:type="paragraph" w:styleId="SecH3Child">'
            '  <w:name w:val="Custom H3"/><w:basedOn w:val="SecH3Base"/>'
            '</w:style>'
            '<w:style w:type="paragraph" w:styleId="SecH3Base">'
            '  <w:name w:val="heading 3"/>'
            '</w:style>'
            '<w:style w:type="paragraph" w:styleId="SecH4">'
            '  <w:name w:val="Custom H4"/><w:pPr><w:outlineLvl w:val="3"/></w:pPr>'
            '</w:style>'
            '<w:style w:type="paragraph" w:styleId="TOC1">'
            '  <w:name w:val="toc 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr>'
            '</w:style>'
            '</w:styles>'
        )
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr><w:r><w:t>目录项</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="ChapterH1"/></w:pPr><w:r><w:t>第3章 总体设计</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>章导言。</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="SecH2"/></w:pPr><w:r><w:t>3.1 任务需求</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>节正文。</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="SecH3Child"/></w:pPr><w:r><w:t>3.1.1 航程要求</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>小节正文。</w:t></w:r></w:p>'
            '<w:p><w:pPr><w:pStyle w:val="SecH4"/></w:pPr><w:r><w:t>3.1.1.1 备份航段</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>四级正文。</w:t></w:r></w:p>'
            '</w:body></w:document>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            docx = Path(tmp) / "thesis.docx"
            with zipfile.ZipFile(docx, "w") as zf:
                zf.writestr("word/styles.xml", styles_xml)
                zf.writestr("word/document.xml", doc_xml)
            text = sp.extract_docx_text_safe(docx)
            self.assertIsNotNone(text)
            assert text is not None
            self.assertIn("## 第3章 总体设计", text)
            self.assertIn("### 3.1 任务需求", text)
            self.assertIn("#### 3.1.1 航程要求", text)
            self.assertIn("##### 3.1.1.1 备份航段", text)
            self.assertNotIn("## 目录项", text)
            secs = sp.compute_document_sections(None, text)
            lvl_by_head = {s.heading: s.level for s in secs}
            self.assertEqual(lvl_by_head["第3章 总体设计"], 1)
            self.assertEqual(lvl_by_head["3.1 任务需求"], 2)
            self.assertEqual(lvl_by_head["3.1.1 航程要求"], 3)
            self.assertEqual(lvl_by_head["3.1.1.1 备份航段"], 4)

    def test_chapter_figure_caption_anchors_keep_full_number(self):
        text = (
            "## Results\n\n"
            "Fig. 2 Regional map\n\n"
            "Fig. 2.3 Map of study area\n\n"
            "Fig. 2.0 Reference map\n\n"
            "Fig. S2.3b Panel caption\n\n"
            "Fig. 2.3–2.4 show the samples.\n"
        )
        labels = ["Fig. 2", "Fig. 2.3", "Fig. 2.0", "Fig. S2.3b"]
        sections = sp.compute_document_sections(None, text)
        payload = sp._serialize_diff_sections(sections, {}, {}, set(labels))
        self.assertEqual([p["embed_fig"] for p in payload[0]["paragraphs"]], labels + [""])
        self.assertEqual(sp.parse_figure_label("Fig. 2.0.png")[0], "Fig. 2.0")
        self.assertEqual(sp.parse_figure_label("图2.3研究区示意.png")[0], "Fig. 2.3")
        cited, _, _ = sp._extract_cited_figure_refs(["Fig. 2 and Fig. 2.0—2.1"])
        self.assertEqual(cited, {(2, -1), (2, 0), (2, 1)})

    def test_chapter_figure_numbers_toc_skip_and_embedded_emf_graceful(self):
        """Chapter-numbered figures (图3.1 / Fig. 2.3), TOC caption skipping, and safe invalid EMF skipping."""
        self.assertEqual(sp.parse_figure_label("图3.1 航路示意图"), ("Fig. 3.1", (0, (3, 1), "")))
        self.assertEqual(sp.parse_figure_label("Fig. S2.3b"), ("Fig. S2.3b", (1, (2, 3), "b")))
        cited_main, cited_supp, cited_panels = sp._extract_cited_figure_refs(
            ["如图3.1–3.3所示，see Fig. 2.4a and 附图S1.2。"]
        )
        self.assertEqual(cited_main, {(3, 1), (3, 2), (3, 3), (2, 4)})
        self.assertEqual(cited_supp, {(1, 2)})
        self.assertIn("Fig. 2.4a", cited_panels)

        # TOC figure entry should be skipped in favor of real body caption anchor
        md = (
            "## 插图清单\n\n"
            "图3.1 航路示意图 42\n\n"
            "## 第3章 总体设计\n\n"
            "如图3.1所示。\n\n"
            "图3.1 航路示意图\n"
        )
        secs = sp.compute_document_sections(None, md)
        payload = sp._serialize_diff_sections(secs, {}, {}, {"Fig. 3.1"})
        toc_embeds = [p["embed_fig"] for p in payload[0]["paragraphs"] if p["embed_fig"]]
        body_embeds = [p["embed_fig"] for p in payload[1]["paragraphs"] if p["embed_fig"]]
        self.assertEqual(toc_embeds, [])
        self.assertEqual(body_embeds, ["Fig. 3.1"])

        import base64
        # Embedded PNG with chapter caption works; malformed EMF is skipped gracefully without raising
        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image2.emf"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image3.png"/>'
            '</Relationships>'
        )
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
            ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
            '<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>'
            '<w:p><w:r><w:t>图3.1 航路示意图</w:t></w:r></w:p>'
            '<w:p><w:r><w:drawing><a:blip r:embed="rId2"/></w:drawing></w:r></w:p>'
            '<w:p><w:r><w:t>图3.2 损坏矢量图</w:t></w:r></w:p>'
            '<w:p><w:r><w:drawing><a:blip r:embed="rId3"/></w:drawing></w:r></w:p>'
            '<w:p><w:r><w:t>Fig. S2.3b Panel caption</w:t></w:r></w:p>'
            '</w:body></w:document>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            docx = Path(tmp) / "figs.docx"
            with zipfile.ZipFile(docx, "w") as zf:
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/media/image1.png", png_1x1)
                zf.writestr("word/media/image2.emf", b"NOT_A_VALID_EMF")
                zf.writestr("word/media/image3.png", png_1x1)
            entry = sp.FileEntry(
                abs_path=docx,
                rel_path="figs.docx",
                name="figs.docx",
                stem="figs",
                ext=".docx",
                size=docx.stat().st_size,
                mtime=docx.stat().st_mtime,
                version=None,
                family_key="figs",
                is_noise=False,
            )
            figs = sp.embedded_word_figures(entry)
            self.assertEqual([f.label for f in figs], ["Fig. 3.1", "Fig. S2.3b"])
            self.assertEqual(figs[0].format_tag, "Word · PNG")

    def test_task_b_figure_caption_priority_embedded_and_external(self) -> None:
        """Task B: Prose reference starting with 'Fig. 2.3 shows...' must never steal embed_fig from formal caption; covers embedded, external, captionless, LOF, and multi-figure chapter."""
        import base64
        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )

        # 1. External figures: prose before formal caption + LOF + multiple chapter figures + Chinese prose before caption
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ext_figs"
            md = (
                "# Synthetic Chapter Study\n\n"
                "## List of Figures\n\n"
                "Fig. 2.1 Overview workflow 12\n\n"
                "Fig. 2.3 Map of study area 15\n\n"
                "## 2 Methods\n\n"
                "Fig. 2.3 shows the sample footprint across the synthetic basin.\n\n"
                "图 2.1 展示了整体实验流程与边界。\n\n"
                "Fig. 2.1 Overview workflow\n\n"
                "Fig. 2.2. Pore throat distribution\n\n"
                "Fig. 2.3 Map of study area\n\n"
                "Fig. S2.3b Supplementary calibration curve\n\n"
                + ("Synthetic core analysis text for chapter two. " * 35)
            )
            write_text(root / "manuscript_v2.md", md)
            fdir = root / "figs"
            fdir.mkdir()
            for fn in ("Fig2.1_Workflow.png", "Fig2.2_Pore.png", "Fig2.3_Map.png", "FigS2.3b_Calib.png"):
                (fdir / fn).write_bytes(png_1x1)

            model = sp.analyze_project(root, fig_dir_override="figs")
            payload = sp.build_workbench_payload(model)
            secs = payload["manuscripts"][0]["sections"]
            lof_sec = next(s for s in secs if "List of Figures" in s["heading"])
            m_sec = next(s for s in secs if "2 Methods" in s["heading"])

            # List of Figures must have zero embedded blocks
            self.assertEqual([p["embed_fig"] for p in lof_sec["paragraphs"] if p["embed_fig"]], [])
            # Prose lead-in paragraphs must NOT get embed_fig; formal captions MUST match exact labels
            embeds = [(p["plain"], p["embed_fig"]) for p in m_sec["paragraphs"]]
            self.assertEqual(embeds[0][1], "")  # "Fig. 2.3 shows..."
            self.assertEqual(embeds[1][1], "")  # "图 2.1 展示了..."
            self.assertEqual(embeds[2][1], "Fig. 2.1")
            self.assertEqual(embeds[3][1], "Fig. 2.2")
            self.assertEqual(embeds[4][1], "Fig. 2.3")
            self.assertEqual(embeds[5][1], "Fig. S2.3b")

        # 2. External figure with NO formal caption anywhere: must NOT mis-anchor on prose, figure still stays available for inline ref preview
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "no_caption_figs"
            md = (
                "# Captionless Draft\n\n"
                "## Results\n\n"
                "Fig. 2.3 shows the sample footprint and confirms the trend.\n\n"
                + ("Detailed narrative referencing Fig. 2.3 without a standalone caption block. " * 35)
            )
            write_text(root / "paper_v1.md", md)
            (root / "Fig2.3_Footprint.png").write_bytes(png_1x1)

            model = sp.analyze_project(root)
            self.assertEqual([f.label for f in model["figures"]], ["Fig. 2.3"])
            payload = sp.build_workbench_payload(model)
            res_sec = next(s for s in payload["manuscripts"][0]["sections"] if "Results" in s["heading"])
            self.assertEqual([p["embed_fig"] for p in res_sec["paragraphs"] if p["embed_fig"]], [])

        # 3. Embedded Word figures: prose "Fig. 2.3 shows..." before image + formal caption "Fig. 2.3 Map of study area"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "embedded_docx_figs"
            root.mkdir()
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/img1.png"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/img2.png"/>'
                '</Relationships>'
            )
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
                ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
                ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
                '<w:p><w:r><w:t>Synthetic Thesis</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>Abstract</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>' + ('Synthetic abstract describing field sampling and basin porosity. ' * 10) + '</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>List of Figures</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Fig. 2.3 Map of study area 18</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>2 Results</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Fig. 2.3 shows the sample footprint across the study transect.</w:t></w:r></w:p>'
                '<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>'
                '<w:p><w:r><w:t>Fig. 2.3 Map of study area</w:t></w:r></w:p>'
                '<w:p><w:r><w:drawing><a:blip r:embed="rId2"/></w:drawing></w:r></w:p>'
                '<w:p><w:r><w:t>Fig. S2.3b Panel calibration</w:t></w:r></w:p>'
                '</w:body></w:document>'
            )
            docx_path = root / "thesis_v1_20261201.docx"
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/media/img1.png", png_1x1)
                zf.writestr("word/media/img2.png", png_1x1)

            model = sp.analyze_project(root)
            self.assertEqual([f.label for f in model["figures"]], ["Fig. 2.3", "Fig. S2.3b"])
            payload = sp.build_workbench_payload(model)
            r_sec = next(s for s in payload["manuscripts"][0]["sections"] if "2 Results" in s["heading"])
            self.assertEqual(r_sec["paragraphs"][0]["embed_fig"], "")
            self.assertEqual(r_sec["paragraphs"][1]["embed_fig"], "Fig. 2.3")
            self.assertEqual(r_sec["paragraphs"][2]["embed_fig"], "Fig. S2.3b")

    def test_task_b_file_status_diagnostics_and_json_compat(self) -> None:
        """Task B: Distinguish 51.1 MiB valid DOCX, corrupt DOCX, XML-too-large, empty DOCX, broken active source, and no baseline while keeping v1 JSON compatibility and share isolation."""
        def write_valid_docx(p: Path, body_text: str, extra_blob: bytes | None = None) -> None:
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>Abstract</w:t></w:r></w:p>'
                f'<w:p><w:r><w:t>{body_text}</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>Introduction</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>' + ('Synthetic core sample discussion across multiple layers. ' * 15) + '</w:t></w:r></w:p>'
                '</w:body></w:document>'
            )
            with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_STORED) as zf:
                zf.writestr("word/document.xml", doc_xml)
                if extra_blob is not None:
                    zf.writestr("word/media/large_payload.bin", extra_blob)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "diag_word_proj"
            root.mkdir()
            # 1. Valid readable single manuscript (no baseline)
            write_valid_docx(root / "paper_20261210.docx", "Valid readable synthetic abstract content. " * 12)
            # 2. Valid 51.1 MiB DOCX (exceeds 50 MiB limit)
            big_size = int(51.1 * 1024 * 1024)
            write_valid_docx(root / "oversized_51mb.docx", "Valid text inside oversized package. " * 10, extra_blob=b"\x00" * big_size)
            # 3. Corrupt DOCX (broken ZIP)
            (root / "corrupt.docx").write_bytes(b"NOT_A_ZIP_ARCHIVE")
            # 4. Empty-body valid DOCX (image-only / blank)
            with zipfile.ZipFile(root / "blank.docx", "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p/></w:body></w:document>',
                )
            # 5. Oversized document.xml (> 5 MiB uncompressed, small on disk via deflate)
            huge_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                + '<w:p><w:r><w:t>' + ('A' * (5 * 1024 * 1024 + 200000)) + '</w:t></w:r></w:p>'
                + '</w:body></w:document>'
            )
            with zipfile.ZipFile(root / "huge_xml.docx", "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", huge_xml)

            model = sp.analyze_project(root)
            wi = model["word_index"]
            # Legacy v1 field word_index.unreadable remains list[str]
            self.assertEqual(set(wi["unreadable"]), {"oversized_51mb.docx", "corrupt.docx", "blank.docx", "huge_xml.docx"})
            by_rel = {d["rel"]: d for d in wi["unreadable_details"]}
            self.assertEqual(by_rel["oversized_51mb.docx"]["code"], "size_limit_exceeded")
            self.assertIn("51.1 MiB", by_rel["oversized_51mb.docx"]["reason"])
            self.assertTrue(by_rel["oversized_51mb.docx"]["next_step"])
            self.assertEqual(by_rel["corrupt.docx"]["code"], "corrupt_or_invalid_docx")
            self.assertEqual(by_rel["blank.docx"]["code"], "empty_body")
            self.assertEqual(by_rel["huge_xml.docx"]["code"], "xml_size_limit_exceeded")

            # No-baseline feedback for single readable manuscript
            fs_codes = {(fs["scope"], fs["code"], fs["rel"]) for fs in model["diagnostics"]["file_status"]}
            self.assertIn(("baseline", "no_baseline", "paper_20261210.docx"), fs_codes)
            self.assertIn(("word_scan", "size_limit_exceeded", "oversized_51mb.docx"), fs_codes)
            self.assertIn(("word_scan", "corrupt_or_invalid_docx", "corrupt.docx"), fs_codes)

            # Explicit --manuscript pointing to oversized DOCX gives specific size_limit_exceeded warning & no fake deletions
            m_over = sp.analyze_project(root, manuscript_override="oversized_51mb.docx")
            self.assertEqual(m_over["diffs"][0].sections, [])
            self.assertTrue(any("50 MiB" in w for w in m_over["diagnostics"]["read_warnings"]))
            self.assertTrue(any(fs["scope"] == "active" and fs["code"] == "size_limit_exceeded" for fs in m_over["diagnostics"]["file_status"]))

            # Summary JSON stays v1 compatible; share mode strips internal file_status & word_index
            summary = sp.serialize_summary(model)
            self.assertEqual(summary["schema"], "scientific-project-viewer.summary.v1")
            share_payload = sp.build_workbench_payload(model, share_mode=True)
            self.assertNotIn("file_status", share_payload["diagnostics"])
            self.assertNotIn("read_warnings", share_payload["diagnostics"])
            self.assertEqual(share_payload["word_index"], {})

        # Indexed anchor missing (原稿失效) falls back cleanly and emits indexed_anchor_missing notice
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "broken_index"
            write_text(root / "outputs" / "INDEX.md", "## 主稿入口\n- 日常主稿：`01_主稿/deleted_v9.md`\n")
            write_text(root / "01_主稿" / "manuscript_v2.md", "# Study\n\n## Abstract\n\n" + ("Synthetic valid fallback manuscript text. " * 35))
            model = sp.analyze_project(root)
            self.assertEqual(model["active_list"][0].rel_path, "01_主稿/manuscript_v2.md")
            self.assertTrue(any(fs["code"] == "indexed_anchor_missing" for fs in model["diagnostics"]["file_status"]))

    def test_task_b_manuscript_selection_boundaries_and_order_basis(self) -> None:
        """Task B: Cover no-Git, same-filename different dirs, cross-dir renamed Word, independent zh/en version series, uncertain order notice, and explicit overrides."""
        import os
        def make_docx(p: Path, heading: str, body: str, mtime: float) -> None:
            p.parent.mkdir(parents=True, exist_ok=True)
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                f'<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>{heading}</w:t></w:r></w:p>'
                f'<w:p><w:r><w:t>{body}</w:t></w:r></w:p>'
                '</w:body></w:document>'
            )
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("word/document.xml", doc_xml)
            os.utime(p, (mtime, mtime))

        # 1. No-Git + same filename in different folders + uncertain chronology (same day, no filename date/version) + explicit override
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "same_name_word"
            root.mkdir()
            base_text = " ".join(
                f"Section sample {i}: synthetic porous sandstone core plug number {i} exhibits permeability {10 + i * 0.4:.1f} mD and throat radius {2 + i * 0.1:.2f} um under confining pressure {5 + i} MPa."
                for i in range(1, 18)
            )
            t0 = 1765000000.0
            make_docx(root / "round1" / "paper.docx", "Abstract", base_text + " First draft note.", t0)
            make_docx(root / "round2" / "paper.docx", "Abstract", base_text + " Second draft note with revision.", t0 + 120)

            model = sp.analyze_project(root)
            self.assertFalse(model["has_git"])
            self.assertEqual(model["diffs"][0].curr_rel, "round2/paper.docx")
            self.assertEqual(model["diffs"][0].prev_rel, "round1/paper.docx")
            # Same basename across dirs must be disambiguated in pair_label and workbench labels
            self.assertEqual(model["diffs"][0].pair_label, "round1/paper.docx → round2/paper.docx")
            lang_info = model["word_index"]["languages"]["en"]
            self.assertTrue(lang_info["order_uncertain"])
            self.assertIn("--manuscript", lang_info["order_note"])
            payload = sp.build_workbench_payload(model)
            disp_labels = [v["display_label"] for v in payload["manuscripts"][0]["all_versions"]]
            self.assertTrue(any("round1/paper.docx" in x for x in disp_labels))
            self.assertTrue(any("round2/paper.docx" in x for x in disp_labels))

            # Explicit override reverses active/baseline cleanly
            ov = sp.analyze_project(root, manuscript_override="round1/paper.docx", baseline_override="round2/paper.docx")
            self.assertEqual(ov["diffs"][0].curr_rel, "round1/paper.docx")
            self.assertEqual(ov["diffs"][0].prev_rel, "round2/paper.docx")

        # 2. Cross-directory renamed Word + independent Chinese (v1-v3) & English (v1-v2) version sequences
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bilingual_cross_dir"
            en_base = " ".join(
                f"Observation {i}: multi-phase synthetic brine displacement across fractured bed {i} yields residual saturation {0.15 + i * 0.01:.2f} with capillary index {i * 1.7:.1f}."
                for i in range(1, 18)
            )
            zh_base = " ".join(
                f"第{i}组虚构岩心实验表明致密砂岩孔隙度为{8 + i * 0.3:.1f}%且渗透率在围压{10 + i}兆帕下呈非线性衰减趋势。"
                for i in range(1, 18)
            )
            t0 = 1764000000.0
            make_docx(root / "drafts_en" / "initial_en_20261201.docx", "Abstract", en_base + "Version one.", t0)
            make_docx(root / "submit_en" / "renamed_final_en_20261205.docx", "Abstract", en_base + "Version two revised.", t0 + 86400 * 4)

            write_text(root / "01_zh" / "paper_v1_zh.md", "# 虚构中文研究\n\n## 摘要\n\n" + zh_base + "第一版。")
            write_text(root / "01_zh" / "paper_v2_zh.md", "# 虚构中文研究\n\n## 摘要\n\n" + zh_base + "第二版。")
            write_text(root / "01_zh" / "paper_v3_zh.md", "# 虚构中文研究\n\n## 摘要\n\n" + zh_base + "第三版。")

            model = sp.analyze_project(root)
            by_lang = {d.lang: d for d in model["diffs"]}
            self.assertEqual(set(by_lang.keys()), {"en", "zh"})
            self.assertEqual(by_lang["en"].curr_rel, "submit_en/renamed_final_en_20261205.docx")
            self.assertEqual(by_lang["en"].prev_rel, "drafts_en/initial_en_20261201.docx")
            self.assertEqual(by_lang["zh"].curr_rel, "01_zh/paper_v3_zh.md")
            self.assertEqual(by_lang["zh"].prev_rel, "01_zh/paper_v2_zh.md")

    def test_real_corpus_regressions_hyphens_ooxml_latex_deps_and_short_word(self) -> None:
        """Synthesized regressions from external real-world corpus: <w:noBreakHyphen/> + Chinese 图 1-1 captions, Strict OOXML & alternate doc path, LaTeX \\input child exclusion, and short-Word fallback."""
        import base64
        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )

        # 1. Word <w:noBreakHyphen/> in Chinese chapter caption "图 1-1" and "图 3-10"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "zh_hyphen_docx"
            root.mkdir()
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/img1.png"/>'
                '</Relationships>'
            )
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
                ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
                ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>摘要</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>' + ('本文研究虚构多孔介质流体输运规律，相关结果如图 1' ) + '</w:t><w:noBreakHyphen/><w:t>1 与图 3</w:t><w:noBreakHyphen/><w:t>10 所示。' + ('补充说明文本。' * 40) + '</w:t></w:r></w:p>'
                '<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>'
                '<w:p><w:r><w:t>图 1</w:t><w:noBreakHyphen/><w:t>1 虚构流程示意图</w:t></w:r></w:p>'
                '</w:body></w:document>'
            )
            with zipfile.ZipFile(root / "thesis_zh.docx", "w") as zf:
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/media/img1.png", png_1x1)
            model = sp.analyze_project(root)
            self.assertEqual([f.label for f in model["figures"]], ["Fig. 1.1"])
            self.assertIn("Fig. 3.10", model["diagnostics"]["missing_figures"])
            self.assertNotIn("Fig. 11", model["diagnostics"]["missing_figures"])

        # 2. ISO Strict OOXML namespace + alternate _rels/.rels document path (word/document2.xml)
        with tempfile.TemporaryDirectory() as tmp:
            strict_docx = Path(tmp) / "strict.docx"
            with zipfile.ZipFile(strict_docx, "w") as zf:
                zf.writestr(
                    "_rels/.rels",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument" Target="/word/document2.xml"/>'
                    '</Relationships>',
                )
                zf.writestr(
                    "word/document2.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://purl.oclc.org/ooxml/wordprocessingml/main">'
                    '<w:body><w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>MTNumberStyle=chapter</w:t></w:r>'
                    '<w:r><w:t>Strict OOXML alternate path text.</w:t></w:r></w:p></w:body></w:document>',
                )
            txt, fail = sp.extract_docx_text_with_reason(strict_docx)
            self.assertIsNone(fail)
            self.assertEqual(txt, "Strict OOXML alternate path text.")

        # 3. Multi-file LaTeX must NOT select an \\input-ed English chapter as an independent English manuscript
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "latex_master_child"
            write_text(
                root / "thesis-main.tex",
                "\\documentclass{book}\n\\begin{document}\n"
                "\\chapter{绪论}\n" + ("这是虚构中文学位论文主稿内容。" * 40) + "\n"
                "\\input{chapters/en_chap}\n\\end{document}\n",
            )
            write_text(
                root / "chapters" / "en_chap.tex",
                "\\chapter{English Summary}\n" + ("Synthetic English chapter included by the master thesis file. " * 35) + "\n",
            )
            model = sp.analyze_project(root)
            self.assertEqual([e.rel_path for e in model["active_list"]], ["thesis-main.tex"])

        # 4. Short-Word fallback selects readable short .docx when no standard-length manuscript exists
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "short_word_only"
            root.mkdir()
            with zipfile.ZipFile(root / "short_demo.docx", "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                    '<w:p><w:r><w:t>Short synthetic demo manuscript with an equation.</w:t></w:r></w:p>'
                    '</w:body></w:document>',
                )
            model = sp.analyze_project(root)
            self.assertEqual([e.rel_path for e in model["active_list"]], ["short_demo.docx"])
            self.assertTrue(any(fs["code"] == "short_word_fallback" for fs in model["diagnostics"]["file_status"]))

    def test_section_replace_avoids_false_rename_and_keeps_genuine_renames(self) -> None:
        """Unrelated replaced sections split into delete + insert instead of false rename; genuine renames with similar heading or prose still pair."""
        old_md = (
            "# Original Study Title\n\n"
            "## 表格样本\n\n"
            "这里展示三线表、跨行跨列表格与列宽控制示例。\n\n"
            "## 定理环境\n\n"
            "证明引理一与推论二在闭区间上成立。\n\n"
            "## 研究背景及意义\n\n"
            "多孔介质渗透率演化受孔隙喉道尺寸分布控制，本节讨论其微观机理与工程背景。\n\n"
            "## Experimental Setup\n\n"
            "Core plugs were saturated with synthetic brine at 12 MPa confining pressure and imaged at 2 um resolution.\n"
        )
        new_md = (
            "# Completely Rewritten Paper Name\n\n"
            "## 摘要的写法\n\n"
            "摘要应简明交代研究目的、方法、主要结果与结论。\n\n"
            "## 研究背景及意义（修订版）\n\n"
            "多孔介质渗透率演化受孔隙喉道尺寸分布控制，本节讨论其微观机理与工程背景。\n\n"
            "## Materials and Methods\n\n"
            "Core plugs were saturated with synthetic brine at 15 MPa confining pressure and imaged at 2 um resolution.\n"
        )
        secs = sp.compute_document_sections(old_md, new_md)
        by_head = {s.heading: s for s in secs}
        # Title at document start pairs cleanly
        self.assertEqual(by_head["Completely Rewritten Paper Name"].prev_heading, "Original Study Title")
        # Unrelated sections must NOT falsely pair as renamed
        self.assertIsNone(by_head["摘要的写法"].prev_heading)
        self.assertIn("表格样本", by_head)
        self.assertTrue(all(p.kind == "delete" for p in by_head["表格样本"].paragraphs))
        self.assertIn("定理环境", by_head)
        self.assertTrue(all(p.kind == "delete" for p in by_head["定理环境"].paragraphs))
        self.assertTrue(all(p.kind == "insert" for p in by_head["摘要的写法"].paragraphs))
        # Similar heading & identical body pairs with zero body churn
        self.assertEqual(by_head["研究背景及意义（修订版）"].prev_heading, "研究背景及意义")
        self.assertEqual(by_head["研究背景及意义（修订版）"].added_units, 0)
        self.assertEqual(by_head["研究背景及意义（修订版）"].deleted_units, 0)
        # Renamed heading with overlapping prose pairs cleanly
        self.assertEqual(by_head["Materials and Methods"].prev_heading, "Experimental Setup")

    def test_stage3_git_tex_input_expansion_and_clean_repo_fallback(self) -> None:
        """Stage 3 P0: Git baseline expands \\input{} from commit, detects sub-file-only dirty edits, handles clean repo previous-commit fallback (including CRLF), and guards traversal/cycles."""
        def git(cwd: Path, *args: str) -> None:
            subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

        # 1. Single-commit clean Git repo still falls back to no_baseline
        with tempfile.TemporaryDirectory() as tmp:
            single = Path(tmp) / "single_commit"
            write_text(single / "paper.md", "# Study\n\n## Abstract\n\n" + ("Synthetic single commit text. " * 40))
            git(single, "init", "-q")
            git(single, "config", "user.email", "t@example.com")
            git(single, "config", "user.name", "T")
            git(single, "add", ".")
            git(single, "commit", "-q", "-m", "init")
            m_single = sp.analyze_project(single)
            self.assertEqual(m_single["diffs"][0].source_kind, "none")

        # 2. Multi-file LaTeX Git repo: sub-file-only dirty edit + clean repo fallback + CRLF skip
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tex_git"
            main_tex = (
                "\\documentclass{article}\n"
                "\\title{Porous Flow Study}\n"
                "\\begin{document}\n"
                "\\input{sections/intro}\n"
                "\\input{sections/methods}\n"
                "\\end{document}\n"
            )
            intro_tex = "\\section{Introduction}\n" + ("Porous sandstone flow background and synthetic motivation. " * 30) + "\n"
            methods_v1 = "\\section{Methods}\nCore plugs were tested at confining pressure 12.0 MPa across five cycles.\n"
            methods_v2 = "\\section{Methods}\nCore plugs were tested at confining pressure 15.5 MPa across five cycles.\n"
            write_text(root / "main.tex", main_tex)
            write_text(root / "sections" / "intro.tex", intro_tex)
            write_text(root / "sections" / "methods.tex", methods_v1)
            # Cycle & traversal test files
            write_text(root / "cyc_a.tex", "\\input{cyc_b}\n")
            write_text(root / "cyc_b.tex", "\\input{cyc_a}\n")
            write_text(root / "trav.tex", "\\input{../outside}\n")
            git(root, "init", "-q")
            git(root, "config", "user.email", "t@example.com")
            git(root, "config", "user.name", "T")
            git(root, "add", ".")
            git(root, "commit", "-q", "-m", "v1")

            # Cycle and traversal guards on read_git_tex_with_inputs
            self.assertIsNotNone(sp.read_git_tex_with_inputs(root, "HEAD", "cyc_a.tex"))
            self.assertIsNone(sp._normalize_git_rel("../outside.tex"))
            self.assertIsNone(sp._normalize_git_rel("/etc/passwd"))

            # Dirty ONLY sub-file sections/methods.tex (main.tex untouched)
            write_text(root / "sections" / "methods.tex", methods_v2)
            m_dirty = sp.analyze_project(root)
            d_dirty = m_dirty["diffs"][0]
            self.assertEqual(d_dirty.source_kind, "workspace")
            self.assertIn("上次保存", d_dirty.pair_label)
            # Must NOT mark the entire intro section as newly added
            self.assertLess(d_dirty.total_added, 30)
            mcs = [c for s in d_dirty.sections for p in s.paragraphs for c in p.measurement_changes]
            self.assertTrue(mcs, "Expected real measurement change 12.0 MPa -> 15.5 MPa")

            # Commit v2 (clean tree) and write CRLF in working tree to mimic Windows checkout
            git(root, "add", ".")
            git(root, "commit", "-q", "-m", "v2")
            (root / "main.tex").write_bytes(main_tex.replace("\n", "\r\n").encode("utf-8"))
            m_clean = sp.analyze_project(root)
            d_clean = m_clean["diffs"][0]
            self.assertEqual(d_clean.source_kind, "workspace")
            self.assertIn("Git ", d_clean.pair_label)
            self.assertGreater(d_clean.total_added, 0)
            self.assertGreater(d_clean.total_deleted, 0)
            self.assertLess(d_clean.total_added, 30)

    def test_stage3_bilingual_word_figures_oversized_and_banner_consistency(self) -> None:
        """Stage 3 P0: Bilingual .docx+.tex keeps Word embedded figures, registers >8 MiB embedded PNG without false missing_figures, and keeps unreferenced_figures aligned with figures panel."""
        import base64
        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )
        # Valid PNG header > 8 MiB payload (stored uncompressed -> ~8.2 MiB inside ZIP)
        big_png = png_1x1 + (b"\x00" * (int(8.2 * 1024 * 1024)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "bilingual_figs"
            zh_dir = root / "01_zh"
            en_dir = root / "02_en"
            fig_dir = root / "03_figures"
            zh_dir.mkdir(parents=True)
            en_dir.mkdir(parents=True)
            fig_dir.mkdir(parents=True)

            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/small.png"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/heavy.png"/>'
                '</Relationships>'
            )
            doc_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/main"'
                ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
                ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
                '<w:p><w:pPr><w:outlineLvl w:val="0"/></w:pPr><w:r><w:t>摘要</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>' + ('本文分析虚构样本如图 1-1 与图 4-1 所示。' * 15) + '</w:t></w:r></w:p>'
                '<w:p><w:r><w:drawing><a:blip r:embed="rId1"/></w:drawing></w:r></w:p>'
                '<w:p><w:r><w:t>图 1-1 小图示例</w:t></w:r></w:p>'
                '<w:p><w:r><w:drawing><a:blip r:embed="rId2"/></w:drawing></w:r></w:p>'
                '<w:p><w:r><w:t>图 4-1 大体积内嵌图</w:t></w:r></w:p>'
                '</w:body></w:document>'
            )
            with zipfile.ZipFile(zh_dir / "thesis_zh.docx", "w", compression=zipfile.ZIP_STORED) as zf:
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)
                zf.writestr("word/media/small.png", png_1x1)
                zf.writestr("word/media/heavy.png", big_png)

            write_text(
                en_dir / "paper_en.tex",
                "\\documentclass{article}\n\\begin{document}\n\\section{Intro}\n"
                + ("Synthetic English companion paper discussing porous media transport. " * 35)
                + "\n\\end{document}\n",
            )
            (fig_dir / "Fig02_Unref.pdf").write_bytes(b"%PDF-1.4\n%stub\n")

            model = sp.analyze_project(root)
            by_label = {f.label: f for f in model["figures"]}
            self.assertIn("Fig. 1.1", by_label)
            self.assertTrue(by_label["Fig. 1.1"].previewable)
            self.assertTrue(by_label["Fig. 1.1"].embedded)
            self.assertIn("Fig. 4.1", by_label)
            self.assertFalse(by_label["Fig. 4.1"].previewable)
            self.assertTrue(by_label["Fig. 4.1"].embedded)
            self.assertIn(">8MB", by_label["Fig. 4.1"].format_tag)
            self.assertNotIn("Fig. 4.1", model["diagnostics"]["missing_figures"])
            # Unreferenced Fig. 2 reported in diagnostics MUST also exist in figures panel
            self.assertIn("Fig. 2", model["diagnostics"]["unreferenced_figures"])
            self.assertIn("Fig. 2", by_label)

            # Share payload exposes embedded flag cleanly without local paths
            share = sp.build_workbench_payload(model, share_mode=True)
            share_by_lbl = {f["label"]: f for f in share["figures"]}
            self.assertTrue(share_by_lbl["Fig. 4.1"]["embedded"])

    def test_stage3_latex_cleaning_math_tables_figures_and_macros(self) -> None:
        """Stage 3 P0: Preamble/comments stripped (keeping \\%), equation/align*/\\[...\\] rendered, tabular converted to HTML table, \\includegraphics discovered (skipping commented figures), and prose macros cleaned."""
        import base64
        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tex_clean"
            (root / "figs").mkdir(parents=True)
            (root / "figs" / "hero_plot.png").write_bytes(png_1x1)
            (root / "figs" / "panel_a.png").write_bytes(png_1x1)
            (root / "figs" / "panel_b.png").write_bytes(png_1x1)
            (root / "figs" / "commented_out.png").write_bytes(png_1x1)
            tex = (
                "\\documentclass{article}\n"
                "\\graphicspath{{figs/}}\n"
                "\\DeclareTableAsset{dummy}{foo}\n"
                "\\title{Synthetic \\textbf{Transformer} Study}\n"
                "\\begin{document}\n"
                "\\section{Results}\n"
                "%TODO remove this comment\n"
                "Accuracy reached 95\\% in Table~\\ref{tab:res} % inline comment\n"
                "with \\textcolor{black}{highlighted $\\sigma_{\\max}$ stress} and \\textbf{bold} \\cite{smith2025}. "
                + ("Additional synthetic evaluation prose describing model scaling and benchmark methodology across datasets. " * 20)
                + "\n\n"
                "\\begin{equation}\n"
                "E = mc^2 \\label{eq:e}\n"
                "\\end{equation}\n\n"
                "\\begin{align*}\n"
                "a &= b + c \\\\\n"
                "d &= e + f\n"
                "\\end{align*}\n\n"
                "\\[ x = \\frac{1}{2} \\]\n\n"
                "\\begin{table}[t]\n"
                "\\caption{Summary results.}\n"
                "\\begin{tabular}{lcc}\n"
                "\\toprule\n"
                "\\multirow{2}{*}{Model} & \\multicolumn{2}{c}{Score} \\\\\n"
                "\\cmidrule{2-3}\n"
                "& A & B \\\\\n"
                "\\specialrule{1pt}{0pt}{0pt}\n"
                "\\rule{0pt}{2ex}Net & \\boldmath$1.2$ & 3 \\& 4 \\\\\n"
                "\\bottomrule\n"
                "\\end{tabular}\n"
                "\\end{table}\n\n"
                "\\begin{figure}\n"
                "% \\includegraphics{commented_out}\n"
                "% \\caption{Ignored figure}\n"
                "% \\end{figure}\n"
                "\\begin{figure}\n"
                "\\includegraphics[width=0.5\\textwidth]{hero_plot}\n"
                "\\caption{Main workflow.}\n"
                "\\end{figure}\n\n"
                "\\begin{figure}\n"
                "\\includegraphics{panel_a}\n"
                "\\includegraphics{panel_b}\n"
                "\\caption{Dual panels.}\n"
                "\\end{figure}\n"
                "\\end{document}\n"
            )
            write_text(root / "ms.tex", tex)
            model = sp.analyze_project(root)
            d = model["diffs"][0]
            all_plain = "\n".join(p.plain_text for s in d.sections for p in s.paragraphs)
            all_html = "\n".join(p.clean_html for s in d.sections for p in s.paragraphs)

            # Preamble & comments stripped, escaped \% kept
            self.assertEqual(d.sections[0].heading, "Synthetic Transformer Study")
            self.assertNotIn("DeclareTableAsset", all_plain)
            self.assertNotIn("documentclass", all_plain)
            self.assertNotIn("TODO", all_plain)
            self.assertNotIn("inline comment", all_plain)
            self.assertIn("95%", all_plain)
            # Macros cleaned while inline math preserved
            self.assertNotIn(r"\textcolor", all_plain)
            self.assertNotIn("Table~", all_plain)
            self.assertIn("Table [tab:res]", all_plain)
            self.assertIn("[smith2025]", all_plain)
            self.assertIn("math-inline", all_html)
            # Display math blocks rendered cleanly (including align* -> math-grid, not math-raw)
            math_blocks = [p for s in d.sections for p in s.paragraphs if p.block_kind == "math"]
            self.assertEqual(len(math_blocks), 3)
            self.assertTrue(any("math-grid" in p.clean_html for p in math_blocks))
            self.assertFalse(any("math-raw" in p.clean_html for p in math_blocks))
            # Table converted cleanly without rule macro leakage
            tbl_blocks = [p for s in d.sections for p in s.paragraphs if p.block_kind == "table"]
            self.assertEqual(len(tbl_blocks), 1)
            self.assertIn("<table", tbl_blocks[0].clean_html)
            self.assertNotIn("specialrule", tbl_blocks[0].plain_text)
            self.assertNotIn("boldmath", tbl_blocks[0].plain_text)
            self.assertIn("3 & 4", tbl_blocks[0].plain_text)
            # Figures discovered cleanly, commented-out figure excluded
            labels = [f.label for f in model["figures"]]
            self.assertEqual(labels, ["Fig. 1", "Fig. 2a", "Fig. 2b"])
            self.assertNotIn("includegraphics", all_plain)
            self.assertNotIn(r"\begin{figure}", all_plain)

    def test_stage3_batch2_markdown_manubot_and_rich_render(self) -> None:
        """Batch 2: Markdown HTML comment/attr stripping, safe links & scripts, \\textcolor/\\odot/\\mathit, align* in MD, and standalone tabular loop recovery."""
        import rich_render as rr

        # 1. Batch 1 review nits: \textcolor inside render_latex_expr + empty standalone tabular doesn't stop loop
        tc_html = rr.render_latex_expr(r"\textcolor{black}{\bm M} + \mathit{XY} \odot \mathbf{Z}")
        self.assertNotIn(r"\textcolor", tc_html)
        self.assertIn("⊙", tc_html)
        self.assertIn("math-var", tc_html)
        cleaned_tex = sp._clean_tex_tables(
            "\\begin{tabular}{cc}\n\\toprule\n\\bottomrule\n\\end{tabular}\n\n"
            "\\begin{tabular}{cc}\nA & B \\\\\n1 & 2 \\\\\n\\end{tabular}\n"
        )
        self.assertIn("| A | B |", cleaned_tex)
        self.assertIn("| 1 | 2 |", cleaned_tex)

        # 2. Safe links (incl. balanced parens), autolink, reject unsafe schemes, Pandoc ~sub~/^sup^
        _, link_html = rr.render_rich_block(
            "[graph](https://en.wikipedia.org/wiki/Graph_(discrete_mathematics)) "
            "<https://example.org/docs> "
            "[bad](javascript:alert(1)) "
            "[local](file:///tmp/x) "
            "-log~10~ p~empiric~ (*n~target~*)^−0.3^ ~~strike~~ ~10"
        )
        self.assertIn('href="https://en.wikipedia.org/wiki/Graph_(discrete_mathematics)"', link_html)
        self.assertIn('href="https://example.org/docs"', link_html)
        self.assertNotIn('href="javascript:', link_html)
        self.assertNotIn('href="file:', link_html)
        self.assertIn("log<sub>10</sub>", link_html)
        self.assertIn("p<sub>empiric</sub>", link_html)
        self.assertIn("<sup>−0.3</sup>", link_html)
        self.assertIn("~~strike~~", link_html)
        self.assertIn("~10", link_html)

        # 3. HTML comments stripped outside fences, Pandoc attrs stripped, align* inside Markdown rendered
        md = (
            "# Title {.unnumbered}\n\n"
            "## Findings {.page_break_before}\n\n"
            "<!--\nmulti-line discussion comment\nshould not leak\n-->\n\n"
            "See table {#tbl:metanodes} and figure {#fig:x width=\"100%\" .white}.\n\n"
            "```\n<!-- preserved inside code fence -->\n```\n\n"
            "\\begin{align*}\n"
            "P(X = 0) &= 1 - \\lambda \\\\\n"
            "P(X > 0) &= \\frac{\\lambda \\beta^\\alpha}{\\Gamma(\\alpha)}\n"
            "\\end{align*}\n\n"
            + ("Synthetic bioinformatics markdown prose describing path enrichment analysis. " * 25)
        )
        cleaned_md = sp.clean_md_for_review(md)
        self.assertNotIn("multi-line discussion comment", cleaned_md)
        self.assertIn("<!-- preserved inside code fence -->", cleaned_md)
        self.assertNotIn("{.page_break_before}", cleaned_md)
        self.assertNotIn("{#tbl:metanodes}", cleaned_md)
        self.assertNotIn("{#fig:x", cleaned_md)
        secs = sp.compute_document_sections(None, cleaned_md)
        self.assertEqual(secs[1].heading, "Findings")
        math_blocks = [p for s in secs for p in s.paragraphs if p.block_kind == "math"]
        self.assertEqual(len(math_blocks), 1)
        self.assertIn("math-grid", math_blocks[0].clean_html)
        self.assertIn("math-frac", math_blocks[0].clean_html)

        # 4. Template checks for Batch 2 UI polish
        wb_html = (Path(__file__).resolve().parent.parent.parent / "templates" / "workbench.html").read_text(encoding="utf-8")
        self.assertIn("版本与基线说明", wb_html)
        self.assertIn("hasWordLangs || hasActiveDocx", wb_html)
        self.assertIn(".outline-rail { width: 196px; }", wb_html)
        self.assertIn("word-break: normal; overflow-wrap: break-word;", wb_html)
        self.assertIn("margin-left: auto;", wb_html)

    def test_stage3_batch2_dirty_docx_semantics_and_handoff_decisions(self) -> None:
        """Batch 2: DOCX footnotes/endnotes, footnote-only hyperlink doc, textbox paragraph separation without mc:Fallback duplication, gridBefore/gridSpan table, eq tag merge, and handoff checkboxes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dirty_docx_proj"
            root.mkdir()

            # 1. Footnote-only DOCX with external hyperlink must NOT return empty_body
            fn_only = root / "fn_only.docx"
            with zipfile.ZipFile(fn_only, "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                    '<w:p><w:r><w:footnoteReference w:id="1"/></w:r></w:p></w:body></w:document>',
                )
                zf.writestr(
                    "word/_rels/footnotes.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                    'Target="https://example.org/ref" TargetMode="External"/></Relationships>',
                )
                zf.writestr(
                    "word/footnotes.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:t>SEP</w:t></w:r></w:p></w:footnote>'
                    '<w:footnote w:id="1"><w:p><w:hyperlink r:id="rId1"><w:r><w:t>Example Ref</w:t></w:r></w:hyperlink></w:p></w:footnote>'
                    '</w:footnotes>',
                )
                zf.writestr(
                    "word/endnotes.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:endnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:endnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:t>CSEP</w:t></w:r></w:p></w:endnote>'
                    '<w:endnote w:id="2"><w:p><w:r><w:t>Endnote body.</w:t></w:r></w:p></w:endnote>'
                    '</w:endnotes>',
                )
            txt, fail = sp.extract_docx_text_with_reason(fn_only)
            self.assertIsNone(fail)
            self.assertIn("## Footnotes", txt or "")
            self.assertIn("[Example Ref](https://example.org/ref)", txt or "")
            self.assertIn("## Endnotes", txt or "")
            self.assertIn("Endnote body.", txt or "")
            self.assertNotIn("SEP", txt or "")

            # 2. mc:AlternateContent Choice vs Fallback + textbox paragraph separation + gridBefore/gridSpan + equation tag merge
            rich_docx = root / "rich.docx"
            with zipfile.ZipFile(rich_docx, "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
                    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><w:body>'
                    '<w:p><mc:AlternateContent>'
                    '<mc:Choice Requires="wps"><w:txbxContent>'
                    '<w:p><w:r><w:t>Line One</w:t></w:r></w:p>'
                    '<w:p><w:r><w:t>Line Two</w:t></w:r></w:p>'
                    '</w:txbxContent></mc:Choice>'
                    '<mc:Fallback><w:txbxContent><w:p><w:r><w:t>DUP FALLBACK</w:t></w:r></w:p></w:txbxContent></mc:Fallback>'
                    '</mc:AlternateContent></w:p>'
                    '<w:tbl>'
                    '<w:tr><w:trPr><w:gridBefore w:val="1"/></w:trPr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>Span</w:t></w:r></w:p></w:tc></w:tr>'
                    '<w:tr><w:tc><w:p><w:r><w:t>C0</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>C1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>C2</w:t></w:r></w:p></w:tc></w:tr>'
                    '</w:tbl>'
                    '<m:oMathPara><m:oMath><m:r><m:t>A=Ct</m:t></m:r></m:oMath></m:oMathPara>'
                    '<w:p><w:r><w:t>(1.1)</w:t></w:r></w:p>'
                    '</w:body></w:document>',
                )
            rtxt, rfail = sp.extract_docx_text_with_reason(rich_docx)
            self.assertIsNone(rfail)
            self.assertIn("Line One\nLine Two", rtxt or "")
            self.assertNotIn("DUP FALLBACK", rtxt or "")
            self.assertIn("|  | Span |  |", rtxt or "")
            self.assertIn("$$A=Ct$$ (1.1)", rtxt or "")
            secs = sp.compute_document_sections(None, rtxt or "")
            math_p = next(p for s in secs for p in s.paragraphs if p.block_kind == "math")
            self.assertIn('class="math-eqno">(1.1)</span>', math_p.clean_html)

            # 3. Handoff top-level checkboxes without ## Open decisions heading
            write_text(
                root / "MANUSCRIPT-SESSION-HANDOFF.md",
                "# Handoff\n\n- [ ] Confirm scale bar units\n- [ ] Verify uncertainty table\n",
            )
            meta = sp.parse_writing_metadata(root)
            bodies = [d.body for d in meta["decisions"]]
            self.assertEqual(bodies, ["Confirm scale bar units", "Verify uncertainty table"])

    def test_stage3_safe_markdown_link_regex_no_redos(self) -> None:
        """Unclosed long Markdown URLs must render in linear time without catastrophic backtracking."""
        import time
        from rich_render import render_inline_scientific

        adversarial = "[label](https://" + ("a" * 80) + "unclosed_no_paren"
        t0 = time.perf_counter()
        out = render_inline_scientific(adversarial)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.2)
        self.assertIn("https://", out)
        # Balanced parenthesized Wikipedia-style URL still renders as a safe link
        wiki = "[Graph](https://en.wikipedia.org/wiki/Graph_(discrete_mathematics))"
        wiki_html = render_inline_scientific(wiki)
        self.assertIn('href="https://en.wikipedia.org/wiki/Graph_(discrete_mathematics)"', wiki_html)

    def test_stage4_utf16_bom_and_read_limit_diagnosis(self) -> None:
        """P0: UTF-16 LE/BE BOM manuscripts decode cleanly and failures use MAX_TEXT_READ_BYTES."""
        import history_extractor as he

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            v1_le = root / "utf16_le_v1.md"
            v1_be = root / "utf16_be_v1.md"
            bin_f = root / "binary_null.txt"
            big_f = root / "oversized.md"
            v1_le.write_bytes("# Title\n\nPorosity was 12.1%.\n".encode("utf-16-le"))
            v1_le.write_bytes(b"\xff\xfe" + v1_le.read_bytes())
            v1_be.write_bytes(b"\xfe\xff" + "# Title\n\nPorosity was 15.6%.\n".encode("utf-16-be"))
            bin_f.write_bytes(b"NOT_UTF16\x00\x01\x02BINARY")
            big_f.write_bytes(b"a" * (sp.MAX_TEXT_READ_BYTES + 16))

            txt_le, err_le = sp.read_manuscript_text_with_reason(root, v1_le)
            txt_be, err_be = sp.read_manuscript_text_with_reason(root, v1_be)
            self.assertIsNone(err_le)
            self.assertIsNone(err_be)
            self.assertIn("12.1%", txt_le or "")
            self.assertIn("15.6%", txt_be or "")
            self.assertIn("12.1%", he._safe_read(v1_le, root) or "")
            self.assertIsNone(sp.safe_read_text(bin_f))

            # Missing / oversized / binary must diagnose cleanly with MAX_TEXT_READ_BYTES (no NameError)
            _, miss_err = sp.read_manuscript_text_with_reason(root, root / "missing.md")
            _, big_err = sp.read_manuscript_text_with_reason(root, big_f)
            _, bin_err = sp.read_manuscript_text_with_reason(root, bin_f)
            self.assertEqual(miss_err["limit_bytes"], sp.MAX_TEXT_READ_BYTES)
            self.assertEqual(big_err["code"], "size_limit_exceeded")
            self.assertEqual(big_err["limit_bytes"], sp.MAX_TEXT_READ_BYTES)
            self.assertIn("2 MiB", big_err["reason"])
            self.assertEqual(bin_err["limit_bytes"], sp.MAX_TEXT_READ_BYTES)

    def test_stage4_word_table_embedded_figures_same_cell_and_row_paired(self) -> None:
        """P1: embedded_word_figures extracts images from table cells and row-paired layout tables."""
        import zipfile
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
            b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        ns_decl = (
            'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        )
        doc_xml = (
            f'<?xml version="1.0" encoding="UTF-8"?><w:document {ns_decl}><w:body>'
            '<w:tbl><w:tr>'
            '<w:tc><w:p><w:r><a:blip r:embed="rId1"/></w:r></w:p><w:p><w:r><w:t>Fig. 1. Same-cell panel A.</w:t></w:r></w:p></w:tc>'
            '<w:tc><w:p><w:r><a:blip r:embed="rId2"/></w:r></w:p><w:p><w:r><w:t>Fig. 2. Same-cell panel B.</w:t></w:r></w:p></w:tc>'
            '</w:tr></w:tbl>'
            '<w:tbl>'
            '<w:tr><w:tc><w:p><w:r><a:blip r:embed="rId1"/></w:r></w:p></w:tc><w:tc><w:p><w:r><a:blip r:embed="rId2"/></w:r></w:p></w:tc></w:tr>'
            '<w:tr><w:tc><w:p><w:r><w:t>Fig. 3. Row-paired panel C.</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Fig. 4. Row-paired panel D.</w:t></w:r></w:p></w:tc></w:tr>'
            '</w:tbl>'
            '</w:body></w:document>'
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/a.png"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/b.png"/>'
            '</Relationships>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "table_figs.docx"
            with zipfile.ZipFile(docx_path, "w") as z:
                z.writestr("word/document.xml", doc_xml)
                z.writestr("word/_rels/document.xml.rels", rels_xml)
                z.writestr("word/media/a.png", png_bytes)
                z.writestr("word/media/b.png", png_bytes)
            st = docx_path.stat()
            entry = sp.FileEntry(
                rel_path="table_figs.docx", abs_path=docx_path, name=docx_path.name,
                ext=".docx", size=st.st_size, mtime=st.st_mtime,
                stem=docx_path.stem, version=None, family_key="table_figs", is_noise=False,
            )
            figs = sp.embedded_word_figures(entry)
            self.assertEqual(sorted(f.label for f in figs), ["Fig. 1", "Fig. 2", "Fig. 3", "Fig. 4"])

    def test_stage4_tex_code_protection_tables_and_nested_cases(self) -> None:
        """P1: verbatim/lstlisting/minted stay fenced, longtable/tabularx convert cleanly, nested cases render."""
        import rich_render as rr

        tex = (
            "\\documentclass{article}\n\\begin{document}\n"
            "\\section{Code}\n"
            "\\begin{verbatim}\n# printf(\"%d%% cost=$100\\n\", x);\n% keep comment\n\\end{verbatim}\n"
            "\\begin{lstlisting}[language=Python]\n# 50% threshold\nrate = 0.5\n\\end{lstlisting}\n"
            "\\begin{minted}[linenos]{bash}\n# 100% shell comment\necho $HOME\n\\end{minted}\n"
            "\\section{Tables}\n"
            "\\begin{longtable}{lc}\n"
            "\\caption{Long summary} \\\\\n"
            "\\toprule\nName & Val \\\\\n\\midrule\n\\endfirsthead\n"
            "\\toprule\nName & Val \\\\\n\\midrule\n\\endhead\n"
            "Footer \\\\\n\\endfoot\nLastFooter \\\\\n\\endlastfoot\n"
            "A & 1 \\\\\n\\bottomrule\n\\end{longtable}\n"
            "\\begin{table}\\caption{Wide summary}\n"
            "\\begin{tabularx}{\\textwidth}{lX}\nKey & Note \\\\\nK1 & Hello \\\\\n\\end{tabularx}\n\\end{table}\n"
            "\\section{Math}\n"
            "\\begin{align}\nf(x) &= \\begin{cases}\nx^2 & x \\ge 0 \\\\\n-x & x < 0\n\\end{cases} \\\\\n"
            "g(x) &= \\frac{\\alpha}{\\beta}\n\\end{align}\n"
            "\\end{document}\n"
        )
        cleaned = sp.clean_tex_source(tex)
        secs = sp._split_into_sections_with_levels(cleaned)
        self.assertEqual([s[0] for s in secs], ["Code", "Tables", "Math"])
        self.assertIn("% keep comment", cleaned)
        self.assertIn("# 50% threshold", cleaned)
        self.assertIn("# 100% shell comment", cleaned)
        self.assertIn("cost=$100", cleaned)
        # longtable header not duplicated and footer dropped
        tables_sec = next(s for s in secs if s[0] == "Tables")
        tables_txt = "\n".join(tables_sec[1])
        self.assertEqual(tables_txt.count("| Name | Val |"), 1)
        self.assertNotIn("Footer", tables_txt)
        self.assertNotIn("LastFooter", tables_txt)
        self.assertRegex(tables_txt, r"Table \d+\. Long summary")
        self.assertRegex(tables_txt, r"Table \d+\. Wide summary")
        self.assertIn("| Key | Note |", tables_txt)
        # Nested cases inside aligned renders without raw markers
        math_html = rr.render_rich_block(next(s for s in secs if s[0] == "Math")[1][0])[1]
        self.assertIn("math-aligned", math_html)
        self.assertIn("math-cases", math_html)
        self.assertNotIn(r"\begin{cases}", math_html)
        self.assertNotIn("endcases", math_html)

    def test_stage4_workbench_figure_compare_responsive_css(self) -> None:
        """P2: side-by-side figure comparison uses minmax(0,1fr) and responsive wrapping at 1280px."""
        repo_root = Path(__file__).resolve().parents[2]
        html_txt = (repo_root / "templates" / "workbench.html").read_text(encoding="utf-8")
        self.assertIn("grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);", html_txt)
        self.assertIn(".fig-list-rail { width: 180px; }", html_txt)
        self.assertIn(".fig-detail-rail { width: 256px; }", html_txt)
        self.assertIn(".fig-stage-bar {", html_txt)


if __name__ == "__main__":
    unittest.main()
