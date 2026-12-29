from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import research as rs


class ResearchTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        home = Path(td.name).resolve()
        mocked = patch.object(Path, "home", return_value=home)
        mocked.start()
        self.addCleanup(mocked.stop)
        self.root = home / "paper"
        self.root.mkdir()

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_scope_and_history(self):
        self.put("RESEARCH_LOG.md", "## 2025-01-02 · A\n- a@test.org\n## 2025-01-01 · B\n- older")
        self.put("outputs/INDEX.md", "| O-001 | Draft | private | 2025-01-02 | 当前 | hidden |")
        self.put("TASK_MANAGER.md", "## 当前状态摘要\n- **修订稿 v03 待审**")
        d = rs.research(self.root, [])
        self.assertEqual(d["records"]["recent"][0]["title"], "修订稿 v03 待审")
        self.assertEqual(d["outputs"][0]["code"], "O-001")
        self.assertEqual([r["title"] for r in d["journal"]], ["A", "B"])
        for s in ("private", "hidden", "a@test.org"):
            self.assertNotIn(s, str(d))

    def test_profile_table_and_prose(self):
        self.put("VENUE-PROFILE.md", """## 1. Submission
  - Double blinding
## 3. Section-Specific Writing Baselines
### Section: Methods
#### Per-Paper Dispersion
| Source | Words |
| --- | --- |
| A | 90 |
#### Qualitative tendencies
- Describe the sample
#### Function-paired comparison
| P | S | L | R |
### Section: Abstract
- Keep concise""")
        rows, contract = rs.profiles(self.root)
        self.assertEqual(len(contract), 1)
        self.assertEqual(rows[0]["samples"][-1], ["A", "90"])
        self.assertEqual(rows[0]["rules"], ["Describe the sample"])
        self.assertEqual(rows[1]["rules"], ["Keep concise"])
        self.put("VENUE-PROFILE.md", "## 分章节写作\n- 参考样刊\n  - A\n- 核心文风观察\n  - 摘要简洁")
        row = rs.profiles(self.root)[0][0]
        self.assertEqual(row["rules"], ["摘要简洁"])
        self.assertEqual(row["pairs"], ["A"])

    def test_submission_scope_and_missing_files(self):
        self.put("draft/Cover_Letter_v02.md", "do not return content")
        self.put("archive/Highlights.md", "hidden")
        found = rs.materials(self.root, [{"curr_rel": "draft/a.md"}])
        self.assertEqual(found["投稿信"][0]["version"], 2)
        self.assertFalse(found["研究亮点"])
        self.assertNotIn("content", str(found))
        self.assertEqual(rs.research(self.root, [])["profiles"], [])

    def test_lint_bound_to_draft_bytes(self):
        path = self.put("draft.md", "test")
        report = dict(metrics=[dict(path=str(path), errors=1)], checks=dict(mechanical="completed"),
                      findings=[dict(line=3, kind="placeholder", detail="TODO")])
        digest = rs.fingerprint(path)
        rs.save_report(self.root, path, report, digest)
        self.assertEqual(rs.read_report(self.root, path)["findings"][0]["detail"], "TODO")
        self.assertEqual(list(self.root.iterdir()), [path])
        path.write_text("changed", encoding="utf-8")
        self.assertIsNone(rs.read_report(self.root, path))
        with self.assertRaises(ValueError):
            rs.save_report(self.root, path, report, digest)
