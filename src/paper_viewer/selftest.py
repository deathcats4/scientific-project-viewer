# -*- coding: utf-8 -*-
"""不用开窗口就能跑的端到端检查：目录、审阅页面、文本读取、agent 状态。

    py -m paper_viewer.selftest <项目目录>
"""
import sys
import tempfile
from pathlib import Path

from . import project
from .acp import AgentPanel
from .ui import Api


def check(root):
    api = Api(AgentPanel())
    loaded = api.load(str(Path(root).resolve()))
    print(f"项目根: {loaded['root']}")
    print(f"顶层条目: {len(loaded['children'])}")

    first_dir = next(i for i in loaded["children"] if i["dir"])
    print(f"展开 {first_dir['name']}: {len(api.children(first_dir['path']))} 项")

    page = api.build_review()
    print(f"审阅页面: {Path(page['path']).name} {len(page['html']):,} 字符")

    text_file = next((i for i in loaded["children"]
                      if not i["dir"] and i["suffix"] == ".md"), None)
    if text_file:
        body = api.open_text(text_file["path"])
        print(f"读取 {text_file['name']}: {len(body)} 字符")

    summary = api.summary()
    print(f"扫描统计: {summary['total_files']} 个文件, 当前稿 {summary['active']}")
    print(f"agent: {[a['name'] for a in api.agent_status()['agents']]}")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else tempfile.gettempdir()
    check(target)