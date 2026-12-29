import os
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import history_extractor as he
import live_server as ls
import scan_project as sp


def _make_png(width: int = 1200, height: int = 800, dpi: int = 300) -> bytes:
    """Create a tiny valid PNG with IHDR + pHYs + minimal IDAT + IEND."""
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ppu = int(round(dpi / 0.0254))
    phys = struct.pack(">IIB", ppu, ppu, 1)
    # 1x1-style tiny valid deflate stream (enough for header inspection; test does not decode full pixels)
    idat = zlib.compress(b"\x00" + b"\x00\x00\x00" * max(1, min(width, 4)))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"pHYs", phys) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class FigureEvolutionArchiveTests(unittest.TestCase):
    def test_history_extractor_filters_ratio_and_whole_manuscript_noise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "outputs").mkdir()
            (root / "outputs" / "INDEX.md").write_text(
                "\n".join(
                    [
                        "| 编号 | 产出 | 位置 | 日期 | 状态 | 说明 |",
                        "| --- | --- | --- | --- | --- | --- |",
                        "| O-01 | v39 图件精修 | `01_主稿/manuscript_v39.md` | 2026-12-28 | 已定稿 | 完整保留 v37 原图2，图1 保留图2 框并改大写 A/B/图1-B |",
                        "| O-02 | v49 清理校验 | `01_主稿/manuscript_v49.md` | 2026-12-29 | 已定稿 | 彻底删除废弃 Fig8、归档 v38/v39 残留旧图至 _history/legacy_archive/ 并重绘清爽版 Fig6，看板 7 图 1:1 零警告对齐（48 篇文献闭环，manuscript_lint.py errors=0） |",
                    ]
                ),
                encoding="utf-8",
            )
            (root / "TASK_MANAGER.md").write_text(
                "- v39 (2026-12-28): 完整保留 v37 原图2，图1 保留图2 框并改大写 A/B/图1-B\n"
                "- v49 (2026-12-29): 同步删除废弃 Fig8 并重绘 Fig6，看板 7 图 1:1 零警告对齐，manuscript_lint.py --fail-on-placeholders errors=0\n",
                encoding="utf-8",
            )

            hist = he.extract_project_history(root, ["Fig. 1", "Fig. 6"])
            fig1_hist = hist["figure_timelines"].get("Fig. 1", [])
            # Must NOT drag v49 "7 图 1:1" / Fig8 / Fig6 / manuscript_lint noise into Fig. 1
            self.assertFalse(any("v49" in (h.get("version") or "") for h in fig1_hist), fig1_hist)
            self.assertFalse(any("Fig8" in (h.get("detail") or "") or "1:1" in (h.get("detail") or "") for h in fig1_hist), fig1_hist)
            # Must retain v39 Fig. 1 specific change and deduplicate same version across TASK_MANAGER + INDEX
            v39_rows = [h for h in fig1_hist if h.get("version") == "v39"]
            self.assertEqual(len(v39_rows), 1, fig1_hist)
            self.assertIn("图1", v39_rows[0]["detail"])

    def test_scan_figure_versions_legacy_archive_related_files_and_share_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "01_主稿").mkdir()
            (root / "02_数据").mkdir()
            fig_dir = root / "03_图表" / "终版矢量图"
            fig_dir.mkdir(parents=True)
            legacy_dir = root / "_history" / "legacy_archive"
            legacy_dir.mkdir(parents=True)
            (root / "scripts").mkdir()

            (root / "01_主稿" / "manuscript_v39.md").write_text(
                "# 1 引言\n\n"
                "研究区位于青岚盆地北缘（图 1A），看板 7 图 1:1 对齐说明不应误计。\n\n"
                "# 2 样品与结果\n\n"
                "钻孔分布与构造带关系见图 1B。\n\n"
                "图 1 青岚盆地区域地质简图与钻孔位置（底图据示例文献修改）。\n",
                encoding="utf-8",
            )

            cur_png = fig_dir / "Fig1_Regional_Geology_v39.png"
            cur_png.write_bytes(_make_png(2400, 1600, 300))

            # Companion SVG intentionally older than current PNG -> stale=True
            comp_svg = fig_dir / "Fig1_Regional_Geology_v39.svg"
            comp_svg.write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
            old_ts = time.time() - 7200
            os.utime(comp_svg, (old_ts, old_ts))

            # Multiple historical PNGs inside _history/legacy_archive/ (more than 3 to test version stack)
            for idx, v in enumerate((12, 20, 26, 32, 37)):
                old_p = legacy_dir / f"Fig1_Regional_Geology_v{v}.png"
                old_p.write_bytes(_make_png(1200, 800, 300))
                ts = old_ts - (5 - idx) * 600
                os.utime(old_p, (ts, ts))

            # Real dataset & plotting script referencing Fig1
            csv_file = root / "02_数据" / "boreholes.csv"
            csv_file.write_text("id,x,y\nQL1,1,2\n", encoding="utf-8")
            plot_py = root / "scripts" / "plot_fig1_map.py"
            plot_py.write_text(
                "df = '02_数据/boreholes.csv'\n"
                "out = '03_图表/终版矢量图/Fig1_Regional_Geology_v39.png'\n",
                encoding="utf-8",
            )

            model = sp.analyze_project(root, skip_image_embed=True)
            payload = sp.build_workbench_payload(model, share_mode=False, live_asset_mode=True)
            fig1 = next(f for f in payload["figures"] if f["label"] == "Fig. 1")

            # 1. Version stack picks up all 5 archived PNGs in newest-first order
            self.assertEqual(len(fig1["versions"]), 5)
            self.assertTrue(fig1["versions"][0]["label"].startswith("v37"))
            self.assertTrue(fig1["versions"][-1]["label"].startswith("v12"))

            # 2. Related files include stale SVG, plotting script, and real CSV dataset
            rel_by_name = {rf["name"]: rf for rf in fig1["related_files"]}
            self.assertIn("Fig1_Regional_Geology_v39.svg", rel_by_name)
            self.assertTrue(rel_by_name["Fig1_Regional_Geology_v39.svg"]["stale"])
            self.assertIn("plot_fig1_map.py", rel_by_name)
            self.assertEqual(rel_by_name["plot_fig1_map.py"]["kind"], "script")
            self.assertIn("boreholes.csv", rel_by_name)
            self.assertEqual(rel_by_name["boreholes.csv"]["kind"], "data")

            # 3. Caption, manuscript citations, and header dimensions extracted accurately
            self.assertIn("青岚盆地区域地质简图", fig1["caption"])
            self.assertEqual(len(fig1["manuscript_refs"]), 2)
            self.assertEqual(fig1["spec"]["width"], 2400)
            self.assertEqual(fig1["spec"]["height"], 1600)
            self.assertEqual(fig1["spec"]["dpi"], 300)
            self.assertFalse(fig1["spec"]["low_res"])

            # 4. Share mode strips local paths, related_files, history, and versions
            share_payload = sp.build_workbench_payload(model, share_mode=True, live_asset_mode=False)
            share_fig1 = next(f for f in share_payload["figures"] if f["label"] == "Fig. 1")
            self.assertEqual(share_fig1["related_files"], [])
            self.assertEqual(share_fig1["versions"], [])
            self.assertEqual(share_fig1["history"], [])
            self.assertEqual(share_fig1["rel_path"], "")
            self.assertEqual(share_fig1["dir"], "")

    def test_resolve_project_file_enforces_root_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            inside = root / "scripts" / "plot.py"
            inside.parent.mkdir()
            inside.write_text("print('ok')\n", encoding="utf-8")
            outside = Path(tmp) / "secret.txt"
            outside.write_text("secret", encoding="utf-8")

            self.assertEqual(ls.resolve_project_file(root, "scripts/plot.py"), inside.resolve())
            self.assertIsNone(ls.resolve_project_file(root, "../secret.txt"))
            self.assertIsNone(ls.resolve_project_file(root, str(outside)))
            self.assertIsNone(ls.resolve_project_file(root, "scripts/missing.py"))

    def test_evolution_heatmap_multi_version_and_share_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ms_dir = root / "01_主稿"
            ms_dir.mkdir()
            (root / "outputs").mkdir()
            (root / "outputs" / "INDEX.md").write_text(
                "| 编号 | 产出 | 位置 | 日期 | 状态 | 说明 |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| O-05 | v5 导师批注返修 | `01_主稿/manuscript_v5.md` | 2026-12-26 | 已定稿 | 导师意见重写讨论章节 |\n",
                encoding="utf-8",
            )
            for v in range(1, 9):
                disc = (
                    "初版讨论内容较简略。\n"
                    if v < 5
                    else f"导师返修后第 {v} 版讨论大幅扩展，北段铀含量均值为 {5.0 + v * 0.1:.1f} μg/g，补充构造稳定度与钙质胶结耦合机制分析。\n" * 6
                )
                body = (
                    "# 1 引言\n\n研究区位于青岚盆地北缘。\n\n"
                    "# 2 样品与方法\n\n本次测试样品保持固定流程。\n\n"
                    f"# 3 讨论\n\n{disc}"
                )
                p = ms_dir / f"manuscript_v{v}.md"
                p.write_text(body, encoding="utf-8")
                ts = time.time() - (9 - v) * 3600
                os.utime(p, (ts, ts))

            model = sp.analyze_project(root, skip_image_embed=True)
            payload = sp.build_workbench_payload(model, share_mode=False, live_asset_mode=True)
            hm = payload.get("evolution_heatmap")
            self.assertIsNotNone(hm)
            self.assertEqual(hm["total_versions"], 8)
            self.assertLessEqual(len(hm["stages"]), 5)
            self.assertEqual(hm["nodes"][0]["ver"], "v1")
            self.assertEqual(hm["nodes"][-1]["ver"], "v8")
            # Methods chapter stayed untouched across all stages
            methods_row = next(r for r in hm["rows"] if "方法" in r["label"])
            self.assertTrue(all(c["lvl"] == 0 for c in methods_row["cells"]))
            # Discussion chapter should show major change with real diff samples
            disc_row = next(r for r in hm["rows"] if "讨论" in r["label"])
            self.assertTrue(any(c["lvl"] >= 2 and len(c["samples"]) > 0 for c in disc_row["cells"]))

            # Share mode must not expose heatmap history
            share_payload = sp.build_workbench_payload(model, share_mode=True, live_asset_mode=False)
            self.assertIsNone(share_payload.get("evolution_heatmap"))


if __name__ == "__main__":
    unittest.main()
