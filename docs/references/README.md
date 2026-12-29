# 外部参考与竞品档案（References & Benchmarks）

本目录用于长期沉淀 `scientific-project-viewer` 在**工作台、桌面客户端、只读审阅、图件对比、批注回传与 Agent 协作**方向查证过的外部项目、成熟交互机制、来源链接及取舍理由。

> **使用约定（给后续开发的作者与 Agent）**
> 1. 遇到具体子模块的设计或交互问题时，先按下方「按模块速查表」定位已有档案，**不要在聊天里从零重复联网检索**。
> 2. 只有当需要核实某个产品的最新变动、深挖某个具体源码文件/协议，或调研新出现的竞品时，再发起增量检索，并按文末模板追加回本目录。
> 3. 所有记录必须区分**验证范围**（仅公开页面/文档检索、已核查源码入口、已在本地安装实测），不编造未核实的参数或链接。

---

## 档案清单

| 文档 | 日期 | 覆盖主题 | 说明 |
| --- | --- | --- | --- |
| [workbench-and-client-benchmarks.md](workbench-and-client-benchmarks.md) | 2026-12-29 | 工作台/客户端方向对标、科研口现状、跨领域参考、推荐理由与推进依据 | 覆盖 A1–D 各阶段可借鉴机制与反面教训，附官方站点与 GitHub 直链 |
| [pdf-figure-extraction-benchmarks.md](pdf-figure-extraction-benchmarks.md) | 2026-12-29 | 学术 PDF 拆图引擎、知识库与科研 Skill 生态调研及本机实测 | 对比 IBM Docling、MinerU、Marker、pdffigures2、PaperQA2，含中文双栏地学期刊实测数据与选型边界 |
| [PRODUCT_MARKET_RESEARCH.md](../../PRODUCT_MARKET_RESEARCH.md) | 2026-12-16 | 产品定位、收费模式与早期邻接产品核查 | Overleaf（含 MCP）、Paperpal、SciSpace、Trinka、Oil Git / Oil Studio 商业模式观察 |
| [ROADMAP.md](../../ROADMAP.md) | 当前阶段 | 桌面版与 Agent 协作开发路线（A1 / A2 / B / C / D） | 架构边界与验收标准；本目录档案为其提供外部参照与决策依据 |

---

## 按研发模块速查（后续开发直接对表）

| 本项目模块 / 问题场景 | 优先参考项目 | 要借的核心机制 | 明确不照搬的边界 | 详录位置 |
| --- | --- | --- | --- | --- |
| **A1 · 桌面壳、多项目切换与草稿隔离** | Oil Git、Codex Desktop、Scrivener、Obsidian | 免登录轻量本地只读窗口；按项目隔离未读/草稿/后台进程；左结构+中正文+右检查器三栏；本地文件夹即工作区 | 不做绑云端的重型编排客户端（参考 Conductor 停云教训）；不另写独立扫描引擎 | [跨领域 1 / 3](workbench-and-client-benchmarks.md#跨领域成熟参考项目详录) |
| **A2 · 批注回传 Agent 与单轮复核闭环** | Plannotator、Annotaitr、dsh-article-review | 拦截/拉起本地审阅页 → 划选批注 → 勾选预览最小上下文 → 精准锚点 Markdown 回传会话；批准/退回双态节奏 | 不在首轮自动改写原稿；不把整段聊天或无关章节打包发送 | [跨领域 1](workbench-and-client-benchmarks.md#1-ai-coding-agent-审阅与多项目桌面工作台) |
| **批注锚点漂移、越界改动检查与轮次追踪** | Reviewable、Linear、`njwfish/manuscript-review` | 跨版本追踪批注状态（已落实 / 位置待核对 / 锚点失效）；检测未授权越界改动；收件箱分诊清零队列 | 不照搬 Git PR 术语；科学结论是否成立仍由作者判断，工具只给证据 | [跨领域 4](workbench-and-client-benchmarks.md#4-专业代码审阅与分诊流) |
| **B · 外部 Agent 读写与改稿上下文溯源** | Overleaf MCP、GitButler、Agent Note | 按项目授权的受限只读查询接口；把 Agent 改稿视为带来源上下文的变更集，而非散乱文件时间戳 | 不开放任意文件写入；不依赖用户理解 Git 分支或 worktree | [跨领域 1](workbench-and-client-benchmarks.md#1-ai-coding-agent-审阅与多项目桌面工作台) |
| **C · 写作经验与跨项目偏好分层** | Obsidian、Plannotator / Coding Agent 规则文件 | 项目专属规则与跨项目个人偏好物理分层；保留来源与停用历史 | 不默认把单篇稿件的私有判断泄漏到其他项目 | [跨领域 3](workbench-and-client-benchmarks.md#3-长文出版与本地知识库) |
| **图件演进、空间框选与导师免账号分享** | Frame.io、Figma Dev Mode、PaperDiff | 同图多版本自动叠层对比（Version Stack）；免账号只读外链审片（Review Link）；画布框选与批注状态双向联动；审阅/编辑物理隔离 | 不引入云端图床托管或账号体系，继续保持离线/单文件分享与本机只读 | [跨领域 2](workbench-and-client-benchmarks.md#2-影视设计审片与空间批注工作台) |
| **无 Git 混杂目录、Word/LaTeX 差异与数值核对** | Scrivener、PaperDiff、`awesome-latex-skills`、`word-for-dobby` | 面向非程序员的命名快照与差异高亮；带单位科学数值按位置前后对照；OOXML 上下标/公式与 LaTeX 词法遮蔽 | 不强制用户迁移到专有云端格式或单文件 Markdown | [科研口 3 / 4](workbench-and-client-benchmarks.md#科研口参考项目详录) |
| **参考文献学习 / 图鉴与样刊知识库展示** | Eagle、Mobbin、Readwise Reader | 渐进披露三栏：单行工具栏 + 左侧窄分类目录（带实时计数）+ 中间纯净图卡（仅图+1行标签）/高亮原句流 + 右侧按需详情检查器 | 不在图卡里堆叠多行图题/长文件名，不垂直堆叠多层筛选横幅 | [跨领域 5](workbench-and-client-benchmarks.md#5-视觉素材库与知识库渐进披露) |
| **参考文献图鉴 PDF 拆图、质检与知识库底座** | IBM Docling、MinerU、PaperQA2、`claude-scientific-skills` | 本地离线 Docling（`docling-layout-heron`）高精度图框 + 同排子图合并 + 缺失图题补挂；公开扫描件按需走 MinerU 融合；`audit-figures` 预检 + `recrop` 定点重裁 | 不靠手写 PyMuPDF 几何规则硬扛多栏排版；不强绑 Zotero 插件手工缓存；不在小库阶段引入重型向量库 | [PDF 解析与知识库档案](pdf-figure-extraction-benchmarks.md) |
| **D · 本地主权与客户端分发风险控制** | Positron、Zettlr、OpenAI Prism（反面）、Conductor（反面） | 文件与状态留在用户本机磁盘，客户端和模型可替换；先用轻量外壳验证复核闭环再投入独立打包 | 不把核心数据锁在云端平台，避免停服或收购导致工作流中断 | [推进依据](workbench-and-client-benchmarks.md#为什么推荐跨领域借鉴与推进当前工作台路线) |

---

## 新增档案条目模板

后续为某个具体模块补查外部项目时，请按以下字段记录到对应专题文档并更新上方速查表：

```markdown
#### <项目名称>
- **来源**：官网 / 仓库 / 文档直链（必填，避免保存跳转短链）
- **核查日期与验证范围**：YYYY-MM-DD｜仅公开页面检索 / 已核查源码（附路径或提交）/ 已本地实测
- **产品定位与核心机制**：一句话定性 + 关键工作流
- **对应本项目模块**：A1 / A2 / B / C / D / 图件 / 分享 / 解析等
- **推荐借鉴点（为什么推荐）**：具体到交互、数据结构或工程边界
- **不照搬的边界（为什么不直接抄）**：与本项目只读、无 Git、单人科研场景的冲突点
```
