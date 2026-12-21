# 桌面工作台（可选组件）

`src/paper_viewer/` 是本仓库的可选桌面外壳：选一个项目文件夹，左侧看目录树，中间显示本仓库生成的审阅页面，右侧把意见交给本地 agent。

技能本体（`SKILL.md`、`scripts/`、`references/`）不依赖它；不装它，命令行与 agent 用法完全不变。

## 运行

```bash
py -m pip install pywebview
set PYTHONPATH=src
py -m paper_viewer                       # 选文件夹
py -m paper_viewer "D:\path\to\project"  # 直接打开目录
```

Windows 用 Edge WebView2 渲染，随 Win11 或已装 Edge 的 Win10 自带。缺失时窗口起不来，需装 Microsoft Edge WebView2 Runtime。

## 它做了什么

| 模块 | 职责 |
|---|---|
| `ui.py` / `ui.html` | pywebview 窗口、文件夹选择、逐层目录树、内嵌审阅页面 |
| `project.py` | 调用本仓库 `scripts/scan_project.py` 的 `analyze_project` / `render_html_document`，外加只读的目录列举与文本读取 |
| `acp.py` | 用 Agent Client Protocol 拉起本地 agent，收发消息 |

扫描、版本识别、对比、批注页面全部来自技能本体，工作台没有另写一套。

## Agent 接入（ACP）

右侧下拉切换 agent，首次使用需本机装好对应 CLI：

| 名称 | 命令 | 前提 |
|---|---|---|
| `claude-code` | `npx -y @zed-industries/claude-agent-acp` | Node.js、`claude` CLI 已登录 |
| `baocode` | `npx -y @zed-industries/claude-agent-acp` | 同 `claude-code`：BaoCode 底层走 Claude Code，没有独立的 ACP 服务 |
| `opencode` | `opencode acp` | 已装 opencode CLI（自带 ACP） |
| `codex` | `npx -y @agentclientprotocol/codex-acp` | Node.js、已登录 Codex |
| `gemini` | `gemini --acp` | 已装 Gemini CLI |

协议用 `protocolVersion: 1`（v2 仍是预览且去掉了客户端文件系统方法）。客户端在 `session/request_permission` 上优先选 `reject_once`；agent 没提供拒绝选项时才允许一次。`fs/write_text_file` 只在项目根目录内接受。

## 打包

```bash
py -m pip install pyinstaller
pyinstaller --windowed --onedir --name ScientificProjectViewer ^
  --collect-all pywebview --collect-all pythonnet --collect-all clr_loader ^
  --add-data "src\paper_viewer\ui.html;paper_viewer" main.py
```

`--onedir` 而不是 `--onefile`：后者每次启动都要解包，窗口出现慢 1–3 秒。

## 边界

- 工作台对项目目录只读；除 agent 请求且位于项目根目录内的写入外，不创建、不改名、不删除文件。
- 历史对比与批注页面保持只读，agent 只在用户输入时被调用。
## 已验证 / 未验证

已在本机实测：窗口打开与三栏渲染、选目录后的目录树、JS→Python 桥接（agent 下拉由 Python 填充）、
生成审阅页面并写入临时目录（样例项目 792 KB）、`py -m paper_viewer DIR` 直接打开目录、
`py -m paper_viewer.selftest DIR` 端到端自检。

未验证：接真实 agent 跑完整一轮。本机 `claude-agent-acp`（`claude-code` 与 `baocode` 共用）返回
`Authentication required`（无独立 Anthropic 登录），`opencode acp` 返回
`Forbidden: API Key 所属分组已删除`，`codex-acp` 返回
`CODEX_API_KEY or OPENAI_API_KEY is not set`；都是凭据问题，不是协议问题——
`claude-agent-acp` 与 `opencode acp` 的握手、版本协商、`session/new`、错误回传都已实测通过。
协议层用假 agent 覆盖在 `tests/test_acp.py`。
