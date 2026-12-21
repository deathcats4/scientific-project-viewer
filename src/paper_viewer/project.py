# -*- coding: utf-8 -*-
"""项目侧：调用本仓库的扫描器，给工作台提供目录树与审阅页面。

扫描、版本识别、渲染全部沿用 scripts/scan_project.py，这里只做按需 import
和结果包装。全程只读。
"""
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCAN_SCRIPT = REPO / "scripts" / "scan_project.py"

TEXT_SUFFIXES = {".md", ".txt", ".tex", ".json", ".yaml", ".yml", ".csv", ".py"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv"}


def _scanner():
    """把本仓库的 scripts/ 放进 sys.path，返回 scan_project 模块。"""
    if str(REPO / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO / "scripts"))
    spec = importlib.util.spec_from_file_location("scan_project", SCAN_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["scan_project"] = module  # dataclass 需要模块已登记
    spec.loader.exec_module(module)
    return module


def tree(root):
    """一层目录清单，按文件夹在前、名称排序；不含递归。"""
    base = Path(root)
    items = []
    for entry in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if entry.name in SKIP_DIRS:
            continue
        items.append({
            "name": entry.name,
            "path": str(entry),
            "dir": entry.is_dir(),
            "size": entry.stat().st_size if entry.is_file() else None,
            "suffix": entry.suffix.lower(),
        })
    return items


def read_text(root, rel_or_abs, limit=200_000):
    path = Path(rel_or_abs).resolve()
    base = Path(root).resolve()
    if base not in path.parents and path != base:
        raise ValueError("path outside the project folder")
    if path.suffix.lower() not in TEXT_SUFFIXES:
        raise ValueError(f"{path.suffix} is not shown as text")
    return path.read_text(encoding="utf-8", errors="replace")[:limit]


def analyze(root):
    """截图之外的机器可读摘要：当前稿、基线、版本分组。"""
    model = _scanner().analyze_project(Path(root))
    return {
        "project": model.get("project_name"),
        "version": model.get("version_tag"),
        "total_files": model.get("total_files"),
        "active": model.get("active"),
        "baseline": model.get("baseline"),
        "word_index": model.get("word_index"),
        "ledger_path": model.get("ledger_path"),
    }


def render(root, out_path):
    """生成离线审阅页面，返回 HTML 路径。"""
    scanner = _scanner()
    model = scanner.analyze_project(Path(root))
    html = scanner.render_html_document(model)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return {"path": str(out), "html": html}


def manifest(root):
    return json.dumps(analyze(root), ensure_ascii=False, indent=1)