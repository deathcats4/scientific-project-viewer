# Scientific Project Viewer · 桌面工作台入口（A1 开发版）

本目录提供可选的 Windows 桌面工作台壳，复用仓库内现有的只读扫描器（`scripts/scan_project.py --serve`）、实时服务与审阅模板，不另写扫描器，也不影响浏览器、Skill 和 CLI 独立使用。

当前实现为**零外部编译依赖的纯 Python 标准库 + Windows Edge 独立应用窗口（WebView2/Chromium 内核）**方案；所有项目切换、进程回收与壳页面接口均与未来阶段 D 的 Tauri 打包解耦。

## 启动方式

在仓库根目录执行：

```powershell
# 1. 启动桌面工作台（Windows 自动打开独立 Edge 应用窗口；支持选目录、最近项目、重扫与错误恢复）
python -B -X utf8 desktop/app.py

# 2. 直接打开指定论文目录（以内置合成样例为例）
python -B -X utf8 desktop/app.py --root "fixtures/synthetic-paper"

# 3. 无终端窗口双击入口（Windows）
pyw desktop/launch.pyw

# 4. 仅启动本地壳服务（便于浏览器直接访问或脚本验收）
python -B -X utf8 desktop/app.py --mode headless
```

## 边界与隔离

- **严格只读**：目标论文目录不写入任何文件；最近项目列表与 Edge 独立配置保存在 `%LOCALAPPDATA%\scientific-project-viewer\desktop-v1\`，批注与草稿保存在 `%LOCALAPPDATA%\scientific-project-viewer\inbox\`。
- **仅载入回环地址**：只接受本窗口启动的 `scan_project.py --serve` 子进程输出的 `http://127.0.0.1:<port>/`（或 `localhost`）回环地址。
- **进程归属与回收**：仅回收本桌面壳实例自行启动的子进程；切换项目、取消扫描或关闭窗口时自动回收，不影响其他进程。
- **同名项目隔离**：按规范化绝对路径哈希计算 `project_id` 与草稿文件，并在最近项目和顶栏显示父目录消歧标签。

## 回归测试

```powershell
python -B -X utf8 -m unittest discover -s scripts/tests -v

# 可选界面回归，需要本机已有 Edge 与 Python Playwright
python -B -X utf8 -m scripts.tests.desktop_smoke
```
