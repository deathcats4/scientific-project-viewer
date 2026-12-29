# 学术 PDF 图件提取、解析引擎与科研知识库调研档案

> **归档目的**：沉淀 2026-12-29 针对 `scientific-reference-atlas`（参考文献学习 / 图鉴与样刊原句库）底层 PDF 拆图与知识库架构的外部调研、本机实测对比与选型边界，避免后续反复重查或重复踩手写几何裁图规则的坑。

---

## 选型结论与架构分工

- **底层拆图与版面检测不再靠手写几何启发式硬扛**：优先采用本机离线可跑的 **IBM Docling**（`docling-layout-heron`）作为默认本地后端，仅用薄适配层补齐“同排紧邻双子图合并”和“缺失图题就近补挂”，再由 PyMuPDF 200 DPI 高清渲染。
- **保留 MinerU 云端作为公开扫描件可选后端**：当遇到自带文字层残缺或纯扫描件（`low_text_pages` 非空）且属于公开文献时，显式使用 `--backend mineru-cloud`（已改为“图题锚定 + MinerU 视觉框融合”，避免纯 MinerU 漏掉矢量地化图或拆碎多联拼版）。
- **暂不接入 Zotero Figure 缓存导入**：适配链路依赖在 Zotero 桌面端逐篇手工触发插件，独立性和通用性不足，近期不投入维护。
- **保留零依赖兜底与质量闭环**：无 Docling 环境自动回退到 PyMuPDF；配合 `audit-figures` 自动预检与 `recrop` 定点重裁形成闭环。

---

## 外部引擎与方案详录

#### IBM Docling
- **来源**：https://github.com/docling-project/docling ｜ https://docling-project.github.io/docling/
- **核查日期与验证范围**：2026-12-29｜**已在本机隔离环境实测**（Windows + Python 3.11 + `docling==2.159.2` + `docling-layout-heron`，纯 CPU，`do_ocr=False`）
- **产品定位与核心机制**：IBM Research 开源文档解析框架（MIT 协议），基于 RT-DETR / Layout-Heron 版面检测与 TableFormer，将 PDF 输出为强类型 AST（`DoclingDocument`），原生带每张图的精确边界框（`prov.bbox`）与图题关联，配套提供 Docling MCP Server。
- **本机实测表现**：
  - 速度：模型权重首次拉取后，纯 CPU 单页耗时 **1.0–1.5 秒**；25 页中文双栏地学期刊论文整篇耗时 **38.08 秒**；13–14 页论文整篇耗时 **28.9–31.0 秒**。
  - 图件召回与精度：在 4 页高难中文双栏页（含跨双栏演化示意图、带顶部图例的稀土配分曲线、紧贴正文下方的三角图、双子图对比图、紧贴页眉的通高柱状图）上 **6/6 一次完整干净**；25 页整篇论文 **11/11 零漏图**，且 6 联显微照片拼版完整保留为 1 张图；在另外两篇中文期刊实测中 **19/19 通过自动质检（0 异常）**。
  - 已知边角（已由薄适配层解决）：紧贴并排双子图（水平间距 `1.4–3.0pt`）会拆为 2 个等高相邻框，需要同排合并；个别通高柱状图 `caption_text` 留空，需要就近匹配下方双语图题块；关闭 OCR 读取旧扫描层 PDF 时会沿用原 PDF 文字层自带错字。
- **推荐借鉴点**：MIT 协议无商用顾虑、纯本地离线不泄露未发表稿件、CPU 可用且对矢量图与复杂多栏布局泛化远胜手写规则。
- **不照搬的边界**：不把 `docling` 设为 `scientific-project-viewer` 核心包的硬依赖；放在 `scientific-reference-atlas` 独立隔离环境 `.venv` 中按需桥接调用。

#### OpenDataLab MinerU
- **来源**：https://github.com/opendatalab/MinerU ｜ https://mineru.net/
- **核查日期与验证范围**：2026-12-29｜**已在本机调用 MinerU Cloud v4 API 实测**（`model_version="vlm"`）
- **产品定位与核心机制**：面向学术论文与中文复杂版面的文档解析工具（`pipeline` 走 DocLayout-YOLO + PaddleOCR，`vlm` 走端到端视觉语言模型），在 OmniDocBench 学术基准上公式、表格与中文 OCR 表现突出。
- **本机实测表现**：
  - 对复杂地质图、构造演化示意图、遥感/岩相照片框选干净，中文扫描件文字提取质量高于原始 PDF 嵌入式 OCR 层。
  - 单独依赖 `vlm` 返回的 `type == "image"` 时，在部分中文期刊 PDF 上会漏掉纯矢量地化曲线/散点图，且会将 6 联显微照片拼版拆成 6 张无图题散图；云端批量解析需排队上传（4 篇约 90–95 秒），且不能用于未发表私密稿件。
- **推荐借鉴点**：作为公开扫描件的可选云端后端，采用“图题锚定 + MinerU 视觉框融合”互补模式。
- **不照搬的边界**：不作为默认首选或私密稿件后端，不把云端 API Token 设为必需条件。

#### Datalab Marker（Surya）
- **来源**：https://github.com/VikParuchuri/marker
- **核查日期与验证范围**：2026-12-29｜仅公开文档与评测对比检索
- **产品定位与核心机制**：基于 Surya OCR 与版面顺序模型的高速 PDF 转 Markdown 流水线，主打大批量吞吐速度。
- **不照搬的边界**：许可协议为 GPL-3.0 + 模型权重 RAIL-M（带商业规模限制），且优化重心在 Markdown 流式转换而非精细矢量图件裁切；已有 Docling + MinerU 组合后无需再引入。

#### AllenAI pdffigures2
- **来源**：https://github.com/allenai/pdffigures2
- **核查日期与验证范围**：2026-12-29｜仅公开仓库与文档检索
- **产品定位与核心机制**：经典学术论文图表提取工具，直接解析 PDF 矢量绘制指令与图题锚点配对。
- **推荐借鉴点**：图题锚定 + 正文块护栏 + 矢量区域聚类的核心思想（已吸收进 `parser_pymupdf.py` 作为零依赖兜底）。
- **不照搬的边界**：强依赖 Java/JVM 运行时且多年未大幅迭代，不适合作为轻量 Python 本地工具的默认依赖。

#### FutureHouse PaperQA2
- **来源**：https://github.com/Future-House/paper-qa
- **核查日期与验证范围**：2026-12-29｜仅公开仓库与论文/基准（LitQA2）检索
- **产品定位与核心机制**：面向科研文献的 Agentic RAG 框架，核心机制为多轮子查询、证据片段打分排序、严格页码/出处溯源与跨论文矛盾核查。
- **推荐借鉴点**：当本地“样刊写法与原句库”扩展到上百篇以上、关键词检索不再够用时，优先借鉴其“分步检索 + 证据打分 + 原文溯源”设计，而不是直接堆黑盒向量摘要。
- **不照搬的边界**：当前十几到几十篇样刊阶段无需引入重型嵌入模型与向量数据库。

#### K-Dense-AI / `claude-scientific-skills` 与 Zotero + Docling MCP 组合
- **来源**：https://github.com/K-Dense-AI/claude-scientific-skills
- **核查日期与验证范围**：2026-12-29｜仅公开仓库与社区方案检索
- **产品定位与核心机制**：开源科研 Agent 技能集合，采用 `SKILL.md + Python CLI` 组织科研检索、数据分析与绘图工作流；社区成熟组合普遍分层为“Zotero MCP 管书目 -> Docling/MinerU 拆文档与图件 -> 上层科研 Skill 读图与写作”。
- **推荐借鉴点**：印证了本项目的分层方向——把解析引擎（`scientific-reference-atlas`）、数据契约（`references-v1`）与审阅工作台（`scientific-project-viewer`）解耦。
- **不照搬的边界**：通用科研 Skill 库不做“目标期刊样刊图鉴 + 当前稿件审阅批注”一体化本地工作台，这一层继续由本项目专注打磨。
