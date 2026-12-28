from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_overview import overview


class OverviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def put(self, name, data):
        (self.root / name).write_text(data, encoding="utf-8-sig")

    def test_current_over_history_and_tasks(self):
        self.put("TASK_MANAGER.md", """## 当前状态摘要
- **收到反馈（2026-01-04）**：a@example.org
- **下一步（按优先级）**：
  1. **核对图例**：第一张图
## 历史状态摘要
- **v04 旧事**
## 当前任务
- **T-002 旧任务**：进行中
## 阻塞项
- 暂无
""")
        self.put("PROJECT_CONTEXT.md", "## 4. 待确认事项\n- [ ] 旧项目")
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        data = overview(self.root)
        self.assertEqual([r["title"] for r in data["next"]], ["核对图例"])
        self.assertEqual([r["date"] for r in data["recent"]], ["2026-01-04"])
        self.assertEqual(data["next"][0]["line"], 4)
        self.assertNotIn("example.org", str(data))
        self.assertNotIn("旧", str(data))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})

    def test_decisions_and_evidence_preserve_scope(self):
        self.put("PROJECT_CONTEXT.md", """## 2. 范围与目标
- 核心问题待确认
## 3. 作者已确认口径
- 单位使用 cm
- 组数仍待作者确认
## 4. 待确认事项
- [x] 已经建立文件夹
- [x] 确认实验边界：只做观察
- [ ] 核对编号
""")
        self.put("MANUSCRIPT-CONTEXT.md", """## 论断状态
| ID | 论断 | 证据入口 | 状态 | 备注 |
|---|---|---|---|---|
| C-001 | 观察 | 图 1 | working，v03 | 核实 |
## 术语表
| 术语 | 当前写法 | 定义/使用边界 | 状态 |
|---|---|---|---|
| A | a | 说明 | pending |
## Claim boundaries
- [accepted] 保留原值
- [provisional] 暂拟
""")
        data = overview(self.root)
        self.assertEqual([r["title"] for r in data["decisions"]], ["保留原值", "单位使用 cm", "确认实验边界：只做观察"])
        self.assertEqual(data["claims"][0]["status"], "working，v03")
        self.assertEqual(data["claims"][0]["evidence"], "图 1")
        self.assertEqual(data["terms"][0]["title"], "a")
        self.assertEqual(len(data["bounds"]), 1)
        self.assertEqual(data["next"][0]["title"], "核对编号")

    def test_missing_invalid_or_unrelated_files(self):
        self.assertFalse(any(overview(self.root).values()))
        self.put("archive.md", "## 阻塞项\n- 无关内容")
        self.put("PROJECT_CONTEXT.md", "## 范围与目标\n- " + "x" * 1048576)
        (self.root / "MANUSCRIPT-CONTEXT.md").write_bytes(b"\xff\xff")
        self.assertFalse(any(overview(self.root).values()))
        self.put("MANUSCRIPT-SESSION-HANDOFF.md", "## Open decisions\n- Review labels\n- See manuscript_v02.md")
        self.assertEqual([r["title"] for r in overview(self.root)["next"]], ["Review labels"])
        self.put("TASK_MANAGER.md", "## 阻塞项\n- 核实来源")
        self.assertEqual([r["title"] for r in overview(self.root)["next"]], ["核实来源"])
