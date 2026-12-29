# Scientific Project Viewer 开发进度总表

> 本页用于让作者和后续 Agent 一眼看清**当前做到哪、哪些真跑通了、下一步该做什么**。  
> 状态只使用 4 档客观口径，不把“仅过单测”写成“界面已验收”：  
> **`未开始`** · **`代码与单测就绪`** · **`合成样例界面验收通过`** · **`真实项目试用通过`**

- **最近更新**：2026-12-29
- **当前开发分支**：`beta`（基于已发布稳定线 `main` `v1.6.1` 演进）
- **相关文档**：[开发路线 ROADMAP.md](../ROADMAP.md) · [外部参考档案 docs/references/](references/README.md) · [桌面入口说明 desktop/README.md](../desktop/README.md)

---

## 一、主线里程碑状态（对应 ROADMAP）

| 阶段 | 模块目标 | 当前状态 | 已有基线与证据 | 当前缺口 / 下一步 |
| --- | --- | --- | --- | --- |
| **稳定基线** | 核心只读扫描、Word 跨目录识别、图件演进与框选批注、数值核对、离线/实时/分享三模式 | `真实项目试用通过` | `main` (`v1.6.1`) 已发布并合入远端 `origin/main` | 保持回归不退化 |
| **beta 审阅增强** | 项目总览、研究与论证、期刊格式、写作经验与自动沿用、六项学术工具预览与本机插件钩子 | `代码与单测就绪` | 已提交至 `beta`（提交 `0f48fd1`–`64f9338`） | 随工作台统一走查并入后续稳定版 |
| **A1** | 桌面工作台壳：选目录、启停本地实时服务、多项目切换、同名项目与草稿隔离、错误恢复 | `代码与单测就绪` | 已提交至 `beta` (`f7ea0ad`)；专项单测 `test_desktop_a1.py` 4 项及全仓库 116 项回归单测均通过（2026-12-29 实测） | **下一步优先**：真人打开桌面壳走完 A1 检查表，确认体验并留存合成样例验收记录 |
| **A2** | 单条批注往返一个真实 Agent（Codex 会话/App Server），同屏对照原句、建议、实际差异与越界改动 | `未开始` | 已有静态交互原型 [docs/prototypes/agent-review.html](prototypes/agent-review.html) 与对标参考（Plannotator / Reviewable） | A1 真人验收后，从 `beta` 切 `feat/a2-agent-handoff` 启动开发 |
| **B** | 外部 Agent 通过本地 MCP 读回项目（摘要、批注、经验、期刊依据）并扩展第二宿主（Antigravity） | `未开始` | 已有本地插件预览与钩子基础（`scripts/academic_bridge.py`） | A2 真实往返跑通后启动 |
| **C** | 写作经验跨会话五步验收、大幅重写证据保护、期刊要求与样刊观察核对深化 | `代码与单测就绪` | 已有 `#learning`、`#venue`、经验库读写接口 | 待结合真实改稿完成五步端到端验收 |
| **D** | 面向开源用户独立交付（Windows 安装包、Tauri/嵌入式 Python、插件安装时解析路径） | `未开始` | 当前采用零编译依赖 Edge `--app` 壳先行验证交互 | A1+A2 真实复用得到验证后再投入独立打包 |

---

## 二、一键验看与回归命令

```powershell
# 1. 启动 A1 桌面工作台并加载内置合成论文（不触碰真实论文）
python -B -X utf8 desktop/app.py --root "fixtures/synthetic-paper"

# 2. 启动浏览器实时工作台对照版
python -B -X utf8 scripts/scan_project.py --root "fixtures/synthetic-paper" --serve --open

# 3. 仅跑 A1 桌面壳专项集成测试
python -B -X utf8 -m unittest scripts.tests.test_desktop_a1 -v

# 4. 跑全仓库回归测试
python -B -X utf8 -m unittest discover -s scripts/tests
```

---

## 三、开发与协作约定

- **分支策略**：`main` 仅保留已验收发布版；`beta` 为工作台集成分支（同步 `origin/beta`）；新里程碑从 `beta` 切 `feat/<阶段-主题>` 分支，自测通过后合回 `beta`。
- **更新纪律**：每完成一个功能或一轮真人验收，同步更新本表状态、日期与证据；不在未实测时越级标注状态。
- **未决工作区核对项**：
  - `scripts/scan_project.py` 中 `MAX_COMPARE_VERSIONS = 8 -> 25` 待确认是否保留并补单测后再单独提交。
  - 根目录工作稿（`DESIGN.md`、`PRODUCT_MARKET_RESEARCH.md`、`PRODUCT_VALIDATION_PLAN.md`）按需核对后显式纳入版本管理。
