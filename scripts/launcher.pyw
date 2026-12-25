# -*- coding: utf-8 -*-
"""桌面入口：选一个论文目录，生成离线审阅网页并在浏览器打开。

    pyw launcher.pyw                 选文件夹
    pyw launcher.pyw DIR [DIR ...]   直接扫描给定目录，跳过选择框
                                       （把文件夹拖到快捷方式图标上即可）

无第三方依赖，只用标准库 tkinter；WebView2 之类的浏览器组件不参与，页面仍在系统浏览器打开。
"""
import pathlib
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox

HERE = pathlib.Path(__file__).resolve().parent
SCAN = HERE / "scan_project.py"


def pick():
    given = [p for p in sys.argv[1:] if pathlib.Path(p).is_dir()]
    if given:
        return given
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    chosen = filedialog.askdirectory(title="选择要审阅的论文文件夹（只读）", mustexist=True)
    root.destroy()
    return [chosen] if chosen else []


def main():
    for folder in pick():
        try:
            subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCAN),
                            "--root", folder, "--open"], check=True)
        except subprocess.CalledProcessError as exc:
            name = pathlib.Path(folder).name or folder
            messagebox.showerror("科研审阅看板", f"{name} 扫描失败（退出码 {exc.returncode}）")


if __name__ == "__main__":
    main()
