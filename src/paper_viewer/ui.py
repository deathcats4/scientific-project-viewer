# -*- coding: utf-8 -*-
"""工作台窗口：左侧目录树，右侧嵌入审阅页面。

pywebview + Edge WebView2。页面由本包自己的 index.html 驱动，
通过 window.pywebview.api.* 调 Python；审阅页面用 iframe 加载生成的 HTML。
"""
import json
import sys
import tempfile
import threading
from pathlib import Path

import webview

from . import project
from .acp import AgentPanel

UI = Path(__file__).with_name("ui.html")
OUT_DIR = Path(tempfile.gettempdir()) / "paper-project-viewer"


class Api:
    # Attributes stay private on purpose: pywebview reflects every public attribute
    # of js_api objects, and a Window among them recurses through .NET's
    # AccessibilityObject until the UI thread blocks.
    def __init__(self, agent: AgentPanel):
        self._agent = agent
        self._root = None
        self._window = None

    def pick_folder(self):
        picked = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if not picked:
            return None
        return self.load(str(Path(picked[0]).resolve()))

    def load(self, root):
        self._root = root
        self._agent.set_root(root)
        return {"root": root, "children": project.tree(root)}

    def children(self, path):
        return project.tree(path)

    def open_text(self, path):
        return project.read_text(self._root, path)

    def build_review(self):
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        return project.render(self._root, OUT_DIR / (Path(self._root).name + ".html"))

    def summary(self):
        return project.analyze(self._root)

    def ask(self, text):
        """把用户的指令和当前审阅上下文交给选中的 ACP agent。"""
        return self._agent.send(text)

    def agent_status(self):
        return self._agent.status()

    def set_agent(self, name):
        return self._agent.select(name)


def run(start=None):
    agent = AgentPanel()
    api = Api(agent)
    page = UI.read_text(encoding="utf-8")
    initial = api.load(str(Path(start).resolve())) if start else None
    payload = json.dumps(initial, ensure_ascii=False).replace("</", "<\\/")
    page = page.replace("{{INITIAL}}", payload)
    window = webview.create_window(
        "Paper Project Viewer",
        html=page,
        js_api=api,
        width=1280,
        height=860,
        min_size=(940, 620),
    )
    api._window = window
    webview.start(gui="edgechromium")
    agent.shutdown()