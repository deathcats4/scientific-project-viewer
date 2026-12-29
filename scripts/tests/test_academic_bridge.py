import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import academic_bridge as bridge
from build_academic_plugins import build, NAME
from build_skill_zip import build_zip


class BridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        self.root = self.home / "项目"
        self.other = self.home / "other"
        self.other.mkdir()
        self.sub = self.root / "01_主稿"
        self.sub.mkdir(parents=True)
        for name in ("scientific-manuscript-editor", "citation-management", "pdf", "scansci-ego",
                     "scansci-svg", "easyplot", "scholar-ppt-cn", "academic-paper-reviewer", "zotero-figure-kb",
                     "mineru-pdf-to-markdown", "pandas-pro", "scientific-literature-downloader"):
            skill = self.root / ".agents/skills" / name / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("example")
        self.lib = bridge.Library(self.root)
        self.row = dict(rule="keep the number", source="source", context="讨论", category="文风", status="learned")
        self.payload = dict(hook_event_name="UserPromptSubmit", cwd=str(self.sub), session_id="s",
                            turn_id="t", prompt="重写讨论 private-prompt")

    def test_isolation_and_material_limits(self):
        self.assertFalse(bridge.hook(self.payload, "codex"))
        bridge.enable(self.root, True)
        self.assertFalse(bridge.hook(dict(self.payload, cwd=str(self.other)), "codex"))
        for prompt in ("盲写引言", "只能使用本段重写", "禁止读取之前的论文", "仅依据附件写作",
                       "不要读取历史记录，润色", "讨论仅限本次材料", "only use this abstract"):
            self.assertTrue(bridge.plan(self.root, prompt, "write")["limited"])
            self.assertFalse(bridge.hook(dict(self.payload, prompt=prompt), "codex"))
        for prompt in ("今天天气如何", "重写讨论\n" + bridge.PREFIX):
            self.assertFalse(bridge.hook(dict(self.payload, prompt=prompt), "codex"))
        self.assertFalse(bridge.dashboard(self.root)["runs"])
        bridge.enable(self.root, False)
        self.assertFalse(bridge.hook(self.payload, "codex"))

    def test_context_and_receipts(self):
        bridge.enable(self.root, True)
        row = self.lib.save(self.row)
        self.lib.save(dict(self.row, rule="soft hint", status="observed"))
        for status in ("candidate", "retired"):
            self.lib.save(dict(self.row, rule="never include", status=status))
        other = bridge.Library(self.other)
        other.save(dict(self.row, rule="never include"))
        other.save(dict(self.row, rule="shared style", status="personal", confirm=True))
        (self.sub / "manuscript_v8.md").write_text("private manuscript")
        result = bridge.hook(self.payload, "codex")["hookSpecificOutput"]["additionalContext"]
        for text in ("keep the number", "soft hint", "shared style", "scientific-manuscript-editor"):
            self.assertIn(text, result)
        self.assertNotIn("never include", result)
        self.assertNotIn("soft hint", bridge.plan(self.root, "图注")["context"])
        self.lib.save(dict(row, rule="new version"))
        (self.sub / "manuscript_v9.md").touch()
        self.assertEqual(bridge.hook(dict(self.payload, hook_event_name="Stop"), "codex"), {})
        run, = bridge.dashboard(self.root)["runs"]
        self.assertEqual((run["before"]["main.md"][0], run["after"]["main.md"][0]), (8, 9))
        self.assertIn("keep the number", [item["text"] for item in run["rules"]])
        file, = bridge.folder_for(self.root).glob("*.json")
        for secret in ("private-prompt", "private manuscript", "keep the number", "soft hint", str(self.root)):
            self.assertNotIn(secret, file.read_text(encoding="utf8"))

    def test_antigravity_once(self):
        bridge.enable(self.root, True)
        p = dict(hookEventName="PreInvocation", conversationId="1", lastUserInput="按 DOI 下载全文",
                 initialNumSteps=1, cwd=str(self.root))
        run = lambda: bridge.hook(p, "antigravity")
        self.assertIn("scientific-literature-downloader", run()["injectSteps"][0]["systemMessage"]["systemMessage"])
        p["initialNumSteps"] += 1
        self.assertFalse(run())
        bridge.hook(dict(p, hookEventName="Stop"), "antigravity")
        self.assertTrue(run())
        self.assertEqual(len(bridge.dashboard(self.root)["runs"]), 2)

    def test_curated_catalog(self):
        self.assertEqual(set(bridge.inventory(self.root)), {"scientific-manuscript-editor", "academic-paper-reviewer",
                         "scientific-literature-downloader", "scansci-svg", "easyplot", "scholar-ppt-cn"})
        self.lib.save(dict(self.row, category="引文"))
        (self.root / "PROJECT_CONTEXT.md").touch()
        for task in ("下载论文PDF全文", "按 DOI 下载全文", "文献下载", "Zotero 缺件", "补齐这些期刊论文的 PDF"):
            result = bridge.plan(self.root, task)
            self.assertEqual(result["skills"], ["scientific-literature-downloader"])
            self.assertEqual(result["rules"] + result["guides"], [])
        for task in ("整理 Zotero", "PDF 转 Markdown", "核查引文", "数据分析", "文献卡", "文献综述",
                     "读取 PDF，不要下载", "Zotero Figure KB 提取原图"):
            self.assertFalse(bridge.plan(self.root, task)["context"], task)
        self.assertEqual(bridge.plan(self.root, "投稿PDF")["skills"], ["scientific-manuscript-editor"])
        self.assertEqual(bridge.plan(self.root, "画散点图")["skills"], ["easyplot"])
        self.assertEqual(bridge.plan(self.root, "学术汇报")["skills"], ["scholar-ppt-cn"])

    def test_routes_and_bundles(self):
        market, agy = build(self.home / "pilot")
        codex = market / "plugins" / NAME
        bridge.enable(self.root, True)
        for package, host in [(codex, "codex"), (agy, "antigravity")]:
            event = self.payload if host == "codex" else dict(
                hookEventName="PreInvocation", cwd=str(self.root), lastUserInput="重写论文", conversationId="a")
            process = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(package / "academic_bridge.py"),
                                      "--host", host], input=json.dumps(event).encode(), capture_output=True,
                                     env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)), check=True)
            self.assertIn("scientific-manuscript-editor", str(json.loads(process.stdout)))
        with zipfile.ZipFile(build_zip("test", self.home / "test.zip")) as package:
            self.assertIsNone(package.testzip())
            self.assertIn("scientific-project-viewer/templates/academic.js", package.namelist())
            self.assertIn("scientific-project-viewer/templates/agent_review.js", package.namelist())
