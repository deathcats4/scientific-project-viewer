# -*- coding: utf-8 -*-
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from paper_viewer import project

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = next(p for p in (ROOT / "fixtures" / "synthetic-paper",
                           ROOT / "vendor" / "scientific-project-viewer" / "fixtures" / "synthetic-paper")
               if p.is_dir())


def test_tree_lists_dirs_first():
    items = project.tree(FIXTURE)
    assert items, "fixture folder has files"
    dirs = [i["dir"] for i in items]
    assert dirs == sorted(dirs, reverse=True)


def test_analyze_finds_manuscript():
    data = project.analyze(FIXTURE)
    assert data["total_files"] > 0
    assert data["active"] or data["word_index"], "scanner reported something to review"


def test_render_writes_page(tmp_path):
    page = project.render(FIXTURE, tmp_path / "page.html")
    text = Path(page["path"]).read_text(encoding="utf-8")
    assert "<html" in text.lower()
    assert "WORKBENCH_DATA" not in text


def test_manifest_is_json():
    assert json.loads(project.manifest(FIXTURE))["total_files"] > 0


def test_read_text_rejects_outside(tmp_path):
    outside = tmp_path / "x.md"
    outside.write_text("x", encoding="utf-8")
    try:
        project.read_text(FIXTURE, outside)
    except ValueError:
        return
    raise AssertionError("escape from the project folder was allowed")
