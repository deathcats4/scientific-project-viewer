---
name: scientific-project-viewer
description: "只读审阅科研论文项目，识别 Markdown、LaTeX 与 Word 稿件版本，生成网页对比并查看图件和批注。用户询问哪份是当前稿、最近改了什么、要不要归档，或要求打开审阅看板、比较版本、读取批注或生成脱敏分享稿时使用。不修改论文正文、移动或删除文件。"
license: MIT
metadata:
  version: "1.6.0"
  status: "ready"
---

# scientific-project-viewer

使用只读 CLI 检查论文项目，按用户需要生成离线审阅页、本机实时看板或项目索引。稿件识别可能存在歧义，归档项只是建议，批注不代表已授权改稿。

## 选择运行方式

| 用户目标 | 运行方式 |
| --- | --- |
| 查看项目总览、当前任务、作者决定和论断依据 | 使用实时地址加 `#overview`。点击记录核对出处和版本，详见 [项目总览](README.md#项目总览)。缺少项目记录时仍可审阅已有稿件和图件 |
| 关联科学论断与图文、查样刊写法、写作检查、投稿材料、研究日志或反馈变化 | 打开实时地址加 `#research/claims` 或[对应栏目](README.md#研究与论证)。按编号找到的正文和图件仅供定位。检查摘要须另行使用可信的外部 `manuscript_lint.py` 生成，未运行的项目不得报通过。 |
| 看当前稿、版本差异、图件或目录建议 | 生成离线 HTML：`scan_project.py --root <项目目录> --out <项目外路径>/paper_viewer.html` |
| 本机 Agent 与浏览器都能访问同一台电脑 | 实时看板：`scan_project.py --root <项目目录> --serve`。把输出的 `LIVE_URL` 提供给用户，并记录 `INBOX_PATH` |
| 盘点 Word 稿件候选或追踪两次索引变化 | 索引：`scan_project.py --root <项目目录> --index-only --json <项目外路径>/index.json`。对比时加 `--since-index <旧索引>`，将结果写入一个新的 `--json` 路径 |
| 生成给导师查看的脱敏网页 | `scan_project.py --root <项目目录> --share --out <项目外路径>/paper_share.html` |
| 读取作者指定的实时批注 | 使用 `read_comments.py`，参数和输出见 [CLI_JSON.md](CLI_JSON.md) |
| 接收「单条交接」的 `suggest_only` 请求 | 仅据请求给出替换建议，原样返回 `task_id` 和 `comment_id`，填写 `source` 与 `suggestion`，只回复 JSON。不得据此写入稿件或台账 |
| 查看作者反馈、样刊学习或版面依据 | 启动实时看板，使用 `LIVE_URL` 后加 `#learning`。离线及分享页不嵌入个人经验库 |
| 选用本地学术 Skill、预览本轮要求或核对插件曾提供的参考 | 打开实时看板 `#academic`。预览仅用于交接。插件记录只说明已返回的上下文，实际读取、采用或修改须另有证据。见[学术工具](README.md#学术工具) |
| 查看期刊格式、投稿指南或样式 | 打开实时看板顶栏的“期刊格式”或在实时地址后加 `#venue`。读取项目内的 `VENUE-FORMAT.md`，第一稿前即可查看。官网链接、文字出处和 PDF 页码可并列使用，无需强制提供 PDF。仅在作者想核对稿件时进入“对照稿件”或 `#venue-compare`。原页预览和结构见 [README](README.md#期刊格式如何交给看板) |

“写作经验”由本机实时服务提供。作者可从已保存批注提炼要求、手动记录，或允许配套写作 Skill 在当前项目自动沿用明确的纠正。审阅后保留的表达仅作文风参考。没有全局监听。未经作者授权不启用采集、不扩大范围。个人记录保存在论文目录外的 `~/.scientific-project-viewer/learning-v1/rules/`。具体边界见 [README](README.md#写作经验)。

远程或隔离环境无法确认浏览器能访问其 `127.0.0.1` 时使用离线 HTML，通过宿主支持的文件链接或下载方式交付。`--share` 用于生成脱敏网页，不要把普通 JSON 摘要或 Word 索引当作分享文件。

表中的脚本名是简写。实际运行时，先按下文定位 Skill 目录，再使用 `python "<skill-dir>/scripts/scan_project.py"` 调用。

## 调用与判断

1. 只扫描作者指定的论文目录。不要因目标不明确而扩大范围。
2. 使用宿主提供的已加载 `SKILL.md` 路径定位本 Skill 目录，再以绝对路径运行 `scripts/scan_project.py` 或 `scripts/read_comments.py`。不要假设 Agent 当前工作目录就是 Skill 目录。Python 需为 3.10 或更新版本；宿主命令名为 `python3` 时相应使用 `python3`。
3. 查看 Word 候选、索引或索引差异时，按需读取 [Word 版本识别与复查指南](WORD_DISCOVERY.md)。识别结果是候选判断。若当前稿或基线不明确，向作者列出关键候选和证据，或请作者用 `--manuscript`、`--baseline` 指定，不要仅按文件名或修改时间断言版本顺序。
4. 读取 `--json` 或批注读取结果前，按需查看 [CLI JSON 输出约定](CLI_JSON.md)。优先报告当前稿路径、对比范围、主要变化和诊断；不要把完整索引、调试评分或稿件正文塞入对话。
5. 目录建议只报告候选文件及理由，不执行移动或删除。扫描器不写入论文目录。
6. 作者要求读取实时批注时，使用启动看板时的 `LIVE_URL`、项目根目录及 `INBOX_PATH`：

   ```bash
   python -B -X utf8 "<skill-dir>/scripts/read_comments.py" --viewer "<LIVE_URL>" --root "<项目目录>" --inbox "<INBOX_PATH>"
   ```

   最近一条使用 `--latest`，最近 N 条使用 `--latest N`。按指定批注筛选时同时提供 `--revision N` 和一个或多个 `--comment-id ID`。只向作者报告所选的 `comments`，并单列 `inactive_comments` 与 `review_required`。核对版本和定位后，将批注作为作者意见交给写作 Agent；没有作者明确授权时不修改稿件，也不写改稿回执。

## 运行约束

- `--out`、`--json`、`--inbox` 和索引文件都必须在论文目录之外。
- 本机实时模式仅适用于 Agent 和浏览器能访问同一台机器的情形。运行期间保持服务进程可用，并将 `LIVE_URL` 交给用户。
- 远程环境应生成离线 HTML。不要把沙箱的 localhost 地址当成用户电脑上的地址。
- 图件历史、旧稿件和改稿台账由扫描器读取并呈现在看板中。默认不要将这些档案全文加载到写作或制图 Agent 上下文。
- 详细界面操作见 [README.md](README.md)，JSON 字段、隐私范围和退出码见 [CLI_JSON.md](CLI_JSON.md)。
