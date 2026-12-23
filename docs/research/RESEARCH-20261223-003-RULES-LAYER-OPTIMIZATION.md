# RESEARCH-20261223-003 — Rules 层算法优化专题：文献调研与 R0–R5 渐进路线

| 字段 | 值 |
|------|-----|
| **document_id** | `RESEARCH-20261223-003` |
| **version** | `v1.0` |
| **status** | `ACTIVE` |
| **created_at** | 2026-12-23（Asia/Shanghai） |
| **owner** | PM + Engineer（文献调研与归档任务 `T-20261223-DOCS-001`） |
| **关联文档** | `RESEARCH-20261223-002-RTS-AI-LITERATURE.md`；`AGENTS.md` §2.2/§4.10；远端 HANDOFF 第五十二至五十五轮"规则层决策树联赛/GBDT/弃权门控/战略状态机 v2"（`/root/rw/rule_agent/`） |
| **论文原件** | 公司服 `/root/rw/RustedStrata/docs/research/papers/2026-12-23/`（本专题 8 篇 arXiv 见附录 A） |

> 证据分级：`[CC]` 原文/实测可核验；`[CT]` 可核验测试；`[IN]` 推断；`[UN]` 未核实。
> **本报告只做文献与路线调研，不批准任何代码/架构/超参变更。** R0 及之后任何落地任务必须按 AGENTS.md §4.1 重新走 `ai-team-workflow`（PM→Architect→人类审批→Engineer→Reviewer）。

---

## 0. 执行摘要

1. 本专题围绕一个问题：**在不推翻现有 `rule_router` / `route_candidates`（读取 `skills/*/route.md` 的 `trigger` / `score_rules` / `reason` 表达式，带 `SKILL_HOLD_CYCLES=3` 滞回，零候选走 `99_fallback`）的前提下，Rules 层如何用文献证据支持的方法渐进优化。**
2. 调研了 8 篇直接相关工作（2021–2026），覆盖：自结晶行为树与安全准入（SCBT）、语义空间程序搜索、反应式程序合成、状态—动作战术分析（SAT-RTS）、Bandit 战略选择、对手策略切换检测（OPS-DeMo）、神经进化+随时学习（NeuroPAL）、CMA-ES 调 BT 参数。
3. 提出 **R0–R5 六级渐进路线**：R0 离线测量现状（只读）→ R1 数值参数黑盒调优 → R2 上下文 Bandit/误差驱动切换（影子）→ R3 replay 规则/对手模式挖掘（人工审批）→ R4 受限 DSL 结构搜索（最高风险，最后做）→ R5 准入固化与版本化。
4. **三条纪律**：① 离线代理指标与在线胜率分开报告，对手池必须 held-out 且多样（EISBot 对 bot 78% vs 对真人 32% 的教训，见 002 文档 §2.4）；② 一次只动一层，参数调优与语义/超参变更按 AGENTS.md §4.10 分开立项、分开审批，禁止夹带；③ 规则产物保持人类可读 diff、证据链与回滚路径，系统输出"建议补丁"而非不可读黑盒权重。
5. 与远端规则层联赛/演进（第五十二至五十五轮，`league_ml.py` / `league_train.py` / `train_trees_v3.py` / `test_gbdt_parity_and_train.py`，模型目录 `/root/rw/rule_agent/models_v3*_docs_v1`、`models_v4*` 等）的关系：本报告为其提供文献与算法支撑（尤其 R0/R1/R3/R5），**但不改变其任何代码与产物**；现状权威描述以远端 HANDOFF 最新章节为准（2026-12-23 归档时已到第五十五轮，见 §5）。

---

## 1. 现状基线（as-built，`[CC]` 来自 AGENTS.md 与工作区侦察）

- 规则层实际形态是 **Rule-Based System / Utility 规则路由**，不是 FSM 代称：
  - `strategy.py` 的 `rule_router` / `route_candidates` 求值各技能 `route.md` 中的 `trigger`、`score_rules`、`reason` 表达式并排序；
  - `SKILL_HOLD_CYCLES = 3` 滞回抑制技能抖动；
  - LLM 在候选集内 `select_skill`，`validate_skill_scope` 当前为**软作用域 + 审计**（仅结构性不支持的 `FORBIDDEN_TOOLS` 被拒）；
  - 零候选显式降级到 `99_fallback`。
- 阈值权威出处已迁移：`skills/profiles/defaults.md` → `profiles/<mode>.md` 两层覆盖（见工作区 `.trae-tmp/config_remote_new.py` 注释）。
- 远端已有规则 ML 资产（第五十二轮，`[CC]` 文件名侦察）：`_rulepatch/` 本地备稿含 `league_ml.py`、`league_train.py`、`offline_v5_exp.py`、`train_trees_v3.py`、`test_gbdt_parity_and_train.py`；远端 `/root/rw/rule_agent/` 有 `models_v3*_docs_v1`、`models_v4*` 等决策树/GBDT 联赛模型。
- 可观测缺口（`[IN]`，需 R0 实测确认，不能直接当结论）：当前缺少对线上规则路由的系统性离线测量——触发率分布、候选集大小分布、规则得分分布、人机一致率、技能切换次数、fallback 率、滞回实际效果等，尚未见统一基线报告。**没有测量基线就做调参/换算法，违反 AGENTS.md 门禁 A（基线诊断依据）与 §4.10 先证据后改动纪律。**

---

## 2. 八篇专题文献

> 论文自称的实验数字均为原文报告值 `[UN]`；本报告未复现。ID/文件名见附录 A 与 002 文档附录 B。

### 2.1 SCBT：Self-Crystallizing Behavior Trees（arXiv:2610.25455，2026-10）

- **注意迁移性**：研究域为无人机故障恢复（控制/机器人领域），不是 RTS；其方法论可迁移，具体成功率不可外推到 RTS `[IN]`。
- **方法**（论文声称）：
  1. 行为树执行失败 → LLM 提出**最小 schema 补丁**（而非整树重写）；
  2. **CMA-ES** 调整补丁相关参数；
  3. **contextual bandit** 决定复用已有补丁库还是新生成；
  4. 三阶段准入：静态检查 → 带不变量监控的 replay 回放 → 相对原树的经验胜率余量；
  5. 入库补丁随 LLM 调用频次/验证积累"结晶"（crystallize）为确定性 BT 节点。
- **自称结果** `[UN]`：3 seeds × 20 episodes，平均 **11±1.4 次** LLM 调用（整树重生成 26 次、无补丁库 22 次）；结晶树 28/33 个节点各含约 2 个补丁；成功率 **97±2%**（未补丁 12%、手写专家树 98%）；离线 replay 决策逐 tick 一致。
- **负面教训（对本项目极有价值）** `[CC/IN]`：
  - 回放环境曾把**风扰误差错误归因于补丁**，误杀了实际有效的恢复策略——提示"回放/仿真保真度不足时，准入指标会错误拒绝好变更"，与本项目坚持官方引擎逐帧 checksum、警惕自研模拟器的立场一致（AGENTS.md §1、RESEARCH-20261221-001）；
  - 仅做静态检查的消融版本，在未见故障上的泛化反而更好——说明**过严/过拟合回放分布的准入可能损害泛化**，准入回归集必须与 held-out 场景平衡。
- **可借鉴构件**：最小补丁 + 三阶段准入 + 结晶为确定性可读结构 + 补丁库 bandit 复用，可直接映射到本项目 `route.md`/技能规则的版本化演进（R4/R5）。

### 2.2 语义空间程序搜索（Moraes & Lelis，arXiv:2405.05431，MicroRTS）

- 代码：`github.com/rubensolv/Library-Induced-Semantic-Spaces`（LICENSE 待核查 `[UN]`）。
- **方法**：先构造一个**行为多样的程序库**来近似策略的语义空间；邻域替换搜索保证相邻程序在行为上确实不同（避免语法不同但行为等价的无效搜索）。
- **结论**（论文声称 `[UN]`）：在 MicroRTS 上样本效率优于纯语法空间的程序搜索。
- **对本项目意义** `[IN]`：若 R4 做规则结构搜索，适应度不应只看"表达式语法差异"，而应以**在固定 replay 回归集上的行为差异**定义邻域，防止搜索在等价规则上空转；MicroRTS 结论同样不可直接外推到完整 RW。

### 2.3 反应式行为程序合成（arXiv:2609.24025，SIGGRAPH Asia 2026）

- **方法**：面向连续游戏几何的 DSL + 反模式（anti-pattern）剪枝；自底向上枚举与自顶向下 coding-agent 草图相结合；14 个基准任务。
- **产物特性**：紧凑、人类可读、可编辑、可移植的反应式程序。
- **对本项目意义** `[IN]`：支持"**人出 DSL 结构与反模式约束，机器做枚举填槽/草图补全**"的路线（对应 R4），而不是让 LLM 直接自由改写 `strategy.py`；DSL 必须先限定在 `route.md` 表达式与受控动作集合内。

### 2.4 SAT-RTS：State–Action Tactical Analysis（arXiv:2606.30090，37 页）

- 本次仅读到摘要级信息 `[UN]`（PDF 已归档，细节待全文复核）。
- **方法（摘要）**：BK-tree 对状态聚类得到聚类中心，多视角距离抽象状态；规则多标签抽取产生可解释战术标签；配套分层可视化与 fitness landscape 可视化。
- **对本项目意义** `[IN]`：与远端第五十二轮决策树/GBDT 联赛的"可解释规则产物"方向一致；BK-tree 聚类 + 多标签战术抽取可用于 R3 从通过严格门的 replay 中挖掘候选规则/战术标签，**产出必须经人工与 Reviewer 审批**才能进入 `route.md`。

### 2.5 Bandit 军师：Command-Conditioned Strategic Selection（Leenders 等，arXiv:2610.11663，2026-10）

- **方法**：约束型 command-conditioned PPO 执行器接收"战略命令元组"；上层用 **Thompson 采样**、基于**局内对手策略估计（而非对手 ID）**选择命令组合；与同预算 flat PPO 对照。
- **自称结果** `[UN]`：4 个最强训练图对手中 3 个显著提升；两个最强 held-out 对手上 0.55→0.97、0.01→0.34。
- **关键启示** `[IN]`：
  1. 决策上下文应是**估计出的对手策略特征**（风格/行为分布），不是记住对手 ID——这与 EISBot"单局天梯分数不足以评估适应性"、OPS-DeMo 的切换检测互相印证；
  2. 下层执行器与上层选择器解耦、同预算对照实验的设计，值得 R2 影子评测借鉴；
  3. 其 PPO 执行器不是本项目当前资产，**不构成立即引入 RL 的理由**（AGENTS.md：RL 为远期可选项）。

### 2.6 OPS-DeMo：在线对手策略切换检测（arXiv:2406.06500）

- **方法**：动态误差衰减（dynamic error decay）在线检测对手策略是否发生切换；AOP（对手策略）信念库 + 预训练响应库，检测到突变即切换响应。
- **对本项目意义** `[IN]`：
  - 为替代/补充固定 `SKILL_HOLD_CYCLES=3` 滞回提供候选：滞回是"时间维度的平滑"，策略切换检测是"证据维度的切换"，二者可结合而非互相替换；
  - 落地顺序必须先 shadow：只记录"若按检测切换会选什么"，与现网滞回决策对比，积累离线一致性/差异案例（R2），不得直接 drive。

### 2.7 NeuroPAL：NEAT + Punctuated Anytime Learning（arXiv:2506.10384，IEEE CoG 2025）

- **方法**：NEAT 神经进化与 **PAL（Punctuated Anytime Learning）** 结合——低保真环境频繁训练、高保真环境周期评测交替，淘汰在低保真过拟合的个体。
- **自称结果** `[UN]`：达到同等水平的训练时间约减半；进化出 proxy 兵营摆放、防御布局等宏观行为。
- **对本项目意义** `[IN]`：
  1. 直接支持 R1 的两级评测设计：**离线 replay/快速模拟器做大批量候选筛选（低保真）→ 官方引擎固定 replay 回归与少量高保真对局做周期验收（高保真）**，避免每个候选都跑昂贵的完整对局；
  2. 再次印证保真度风险：低保真与高保真不一致会错误排序候选（与 SCBT 风扰误归因同理），高保真门不可省略。

### 2.8 CMA-ES 优化行为树参数（arXiv:2109.13050，2021）

- **方法**：不可微策略（BT/规则）的权重、阈值视为黑盒目标 `J(θ)`，用 CMA-ES 做无梯度优化。
- **对本项目意义** `[IN]`：这是 R1 最直接的算法选项之一——`score_rules` 中的权重/阈值、`SKILL_HOLD_CYCLES`（整型）等可用 CMA-ES 或 Optuna-TPE 优化；但目标函数定义（离线人机一致率 / 回归 replay 上的代理胜率）必须先冻结并经审批，且严格区分"拟合人类数据"与"在线胜率"两个目标。

---

## 3. R0–R5 渐进路线（调研建议，非已批准计划）

> 总原则：**每一级都可独立交付、独立验收、独立回滚；前一级没有实测证据，不进入下一级。** 任何一级立项都要重走 ai-team-workflow 并满足门禁 A（基线诊断）/门禁 B（最小探针）。

### R0 — 离线测量现状规则路由（只读，最低风险，建议最先立项）

- **做什么**：在通过严格门的 replay（当前严格门通过 452 视角/347 replay，AGENTS.md §5.3，2026-12-21 快照 `[CC]`；使用前需重新统计最新值）上离线重放/埋点统计：
  - 每个 `skill_id` 的触发率、候选命中率、候选集大小分布、`score_rules` 得分分布；
  - 技能切换次数/局、滞回（hold=3）实际拦截次数与延迟；
  - `99_fallback` 率与 fallback 前的候选状态；
  - 规则路由决策与人类 replay 实际动作/技能的一致率（按 replay 分组，禁止 random split）；
  - 与远端第五十二轮决策树联赛模型的预测差异（如可离线对齐）。
- **使用接口/资产**：优先 `rw_infra.replay.parse_replay` 等既有接口（AGENTS.md §3 强制）；复用远端 `rule_agent` 现有离线脚本时只做只读导入，不改其模型。
- **产出**：一份带口径说明的基线报告（数据范围、replay 数、视角数、分组切分、计数器实现、局限性），全部 `[CC]/[CT]` 可复跑。
- **不做什么**：不改任何阈值/代码；不跑新采集；不碰数据集原始文件与 cpuset 0-1。

### R1 — 数值参数黑盒调优（语义不变，需审批 + 等价/对照实验）

- **对象**：`score_rules` 权重与数值阈值、`SKILL_HOLD_CYCLES` 等**数值参数**（不含表达式结构、不新增/删除技能、不改动作语义）。
- **算法**：CMA-ES（arXiv:2109.13050）或 Optuna-TPE；多目标时帕累托报告，禁止只报单一最优。
- **目标与评测（两级，借鉴 NeuroPAL PAL）**：
  1. 低保真/大批量：固定 group split 的离线人机一致率、排序损失、回归 replay 上的代理指标；
  2. 高保真/小批量：官方引擎固定回归 replay + 少量多样对手对局的胜率/质量门，报置信区间与对手池。
- **纪律**：离线代理提升 ≠ 在线提升，两张表分开；参数变更与训练超参（batch/lr/模型结构）严格分开立项（AGENTS.md §4.10）；保留原始参数备份与一键回滚；同 seed/同 replay 列表对照。
- **最小探针（门禁 B）**：先只调 1–2 个参数、小预算（如 ≤200 次评估）验证优化管线与目标函数合理性，再扩大。

### R2 — 上下文 Bandit 与误差驱动切换（先 shadow，后评审是否 drive）

- **内容**：
  - contextual bandit（Thompson 采样 / LinUCB）：上下文 = 态势特征（经济/军事/迷雾/对手策略估计），臂 = 候选技能；
  - 借鉴 OPS-DeMo 的误差衰减切换检测，与固定滞回做对照（不是直接删除滞回）；
  - 借鉴 Bandit 军师：上下文使用对手策略特征而非对手 ID。
- **阶段**：
  1. **shadow**：只记录 bandit 选择 vs 现网 `rule_router` 选择、倾向得分/日志，不接管任何命令；
  2. 离线反事实评估（注意 logging policy 与 propensity 记录，否则无法无偏评估 `[IN]`）；
  3. 评审通过后才允许小比例 drive，并保留即时回退开关。
- **风险**：在线探索可能产生异常对局；drive 必须有硬安全边界（资源/建筑/红线动作仍由确定性规则兜底）与审计账本。

### R3 — Replay 规则与对手模式挖掘（人机协同，产物需审批）

- **内容**：
  - 借鉴 SAT-RTS：BK-tree/聚类中心 + 多标签战术抽取，从通过严格门的 replay 挖掘候选战术标签/规则片段；
  - 借鉴 HMM（Dereszynski 2011，002 文档 §2.5）与贝叶斯建造树（arXiv:1111.3735）构建轻量对手模型（开局、科技/单位生产序列、切换点）；
  - 与远端规则决策树/GBDT 联赛资产对齐，避免重复造轮子。
- **准入**：挖掘结果只是**候选补丁/特征**，必须附 support/置信度、典型 replay 证据片段与反例，经人类 + Reviewer 审批；禁止自动写回 `route.md` 或作为训练标签（证据分级 `[HY]/[UN]` 不得直接入模，AGENTS.md §1）。
- **数据纪律**：只用通过严格门且分组明确的数据；原始 `pairs_v2/`、`replay_commands_519.jsonl` 只读；任何衍生数据集放新目录，禁止删除原始数据。

### R4 — 受限 DSL 规则结构搜索（最高风险，最后做）

- **内容**：在受控 DSL（`route.md` 表达式 + 白名单函数/动作 + 反模式剪枝，参考 arXiv:2609.24025）内，用遗传编程/邻域搜索（参考语义空间 arXiv:2405.05431 的行为差异邻域）或 LLM 最小补丁（SCBT）搜索规则**结构**。
- **为什么最后**：结构变更改变语义、可解释性与审计面，风险远高于数值调参；必须在 R0 基线、R1 调参经验、R3 候选模式与 R5 准入都就绪后才立项。
- **产物要求**：紧凑、人类可读 diff；每个候选附行为差异说明、回归结果与回放证据；LLM 产物不得绕过 DSL 校验直接执行。

### R5 — 准入固化、回归与版本化（贯穿 R1–R4 的基础设施）

- **准入流水线（参考 SCBT 三阶段 + 本项目严格门）**：
  1. **静态检查**：DSL/schema 校验、白名单函数、作用域、反模式、可读性检查；
  2. **固定 replay 回归**：官方引擎回放 + 既有 checksum/质量严格门，保证不破坏保真与关键行为；同时保留 held-out 场景防止"过拟合回放分布"（SCBT 负面教训）；
  3. **经验余量**：相对现网基线在多样对手池上的胜率/一致率余量，带置信区间与最小对局数，未达统计标准则标记"证据不足"而非通过；
  4. **影子运行**：在线 shadow 积累差异案例；
  5. **版本化入库**：通过后写入带版本号的 `route.md`/profile/模型目录，保留人类可读 diff、证据链接、审批记录与回滚方法（恢复上一版本或关闭开关）。
- **与现有 eval gates 关系**：15 项 `dnn_v1.evaluate` 门槛针对 DNN；规则层需要自己的一套回归门（R0 指标的防退化阈值 + 严格门回放），但**不得擅自放宽任何既有 checksum/质量门**（AGENTS.md §5.2"永不放宽"）。

### 路线总表

| 级别 | 目标 | 主要方法来源 | 风险 | 是否改在线行为 | 前置条件 |
|---|---|---|---|---|---|
| R0 | 现状可观测基线 | 离线 replay 统计、`rw_infra` | 低（只读） | 否 | 无（建议立即立项） |
| R1 | 数值参数优化 | CMA-ES / TPE（2109.13050）、PAL（2506.10384） | 中（改阈值） | 审批后是 | R0 基线 + 最小探针 |
| R2 | 自适应选择/切换 | Contextual Bandit、OPS-DeMo、2610.11663 | 中高 | 先 shadow 后 drive | R0 + 日志/propensity |
| R3 | 规则/对手模式挖掘 | SAT-RTS、HMM、贝叶斯建造树、联赛资产 | 中（产物审批） | 否（只产候选） | 严格门数据 + group split |
| R4 | 规则结构搜索 | DSL 合成、语义邻域、SCBT 最小补丁 | 高 | 审批后灰度 | R0/R1/R3/R5 就绪 |
| R5 | 准入与版本化 | SCBT 三阶段 + 本项目严格门 | 低（基础设施） | 否 | 与 R1 起并行建设 |

---

## 4. 三条纪律（落地任何 R 级任务时必须遵守）

1. **指标分离与对手多样性**：离线代理指标（人机一致率、回归得分、loss）与在线/联赛胜率分表报告；训练/回归/held-out 对手严格分开，held-out 池含多样策略而非只对脚本/bot 循环赛。EISBot 对 AIIDE bot 60.6%/对内置约 78% 与对真人 32%/D 级（002 文档 §2.4）是历史警示。所有胜率附对局数与置信区间，样本不足写"证据不足"，禁止用少量对局宣称显著提升。
2. **一次只动一层，变更分类审批**：纯执行/测量优化、数值参数调优、规则语义/结构变更、DNN 超参变更（batch/lr/seed/结构/数据增广）分别立项、分别审批（AGENTS.md §4.10）；同一 PR/变更禁止夹带无关重构与超参调整。未经人类明确批准，不得 kill/暂停正在运行的训练与采集，不得动公司服 cpuset `0-1` 与 `wantong.shop`。
3. **可读产物、证据与回滚**：规则优化的交付物优先是**人类可读的补丁/规则文本 + 证据（replay ID、指标、MD5、命令输出）+ 回滚说明**，而不是不可解释的黑盒权重或直接覆写 `route.md`；任何自动写回必须经过 R5 准入与人类审批；原始数据、原始 replay、权威数据集只允许只读操作与复制变体，禁止删除（AGENTS.md §4.2、`mlp-agent.md` 红线）。

---

## 5. 与远端规则层联赛及第五十五轮最新落地的衔接

### 5.1 归档时远端最新状态（`[CC]` 为"HANDOFF 文本如此记载"；其中测试/训练数字属 HANDOFF 作者记录的 `[CT]`，本次文献归档任务**未复跑**）

2026-12-23 归档前重新只读拉取 `/root/rw/HANDOFF.md`（临时副本 2,691 行 / 278,810 B / md5 `d33c2ffb0bbb493a26b15b3d3358beb4`，拉取时间约 11:00 Asia/Shanghai），其中与规则层直接相关的最新章节：

- 第五十二轮（L2490）：规则层决策树联赛 + "铁锈名=模型名"；第五十三轮（L2515）：联赛首轮观察与三个空转问题修复；第五十四轮（L2566）：双边对称 + 20 分钟满局基准战 + 对局提速 4 倍。
- **第五十五轮（L2643）：规则层五项短板落地——GBDT + 败方/平局样本 + value 胜率头 + 弃权门控 + 显式战略状态机 v2。** HANDOFF 记载的要点：
  - `tests/test_layers.py` 7 项全 PASS（含 `test_strategy` 旧回归、`test_rule_player_mechanism`、stress）；`test_model_compat.py` 在 `models_volcano_uniq10_raid` 旧 112/96 维树与 kNN 上兼容；
  - 导出树 vs LightGBM 原始预测一致性：多分类 max_abs_diff **9.54e-10**、二分类 **5.25e-10**；沙盒 `train_model`（pool_main 10,135 行、8 类）总耗时 8.7s；运行时加载 5 树+值头 0.12s，单动作推理约 0.15–1.21ms；
  - value 胜率头首轮 `n=747、AUC=0.4778`（小样本+旧池噪声），已加 `RULE_VALUE_HEAD_MIN_AUC=0.55` 门控，不达标不启用；旧格式无 `val_auc` 视为不达标；
  - 10:21 部署重启 `rw-rule-league` 后首个 GBDT 挑战者 `candmain_12231023`：intent acc=0.4552 / nll=1.3042 / ece=0.0378，梯子 **0 胜 6 负**（3 对手 × P0/P1，600s/局）；HANDOFF 明确给出归因警告 `[IN]`：**不能把 0-6 直接归因于 GBDT**——旧池样本结构偏斜（produce 仅 3 类）、部署窗口基准战记录跨新旧代码混合，需要 `RULE_ABSTAIN=0` 与 `--engine cart` 的受控对照拆分"模型本身 / 弃权门控 / 策略层"贡献；
  - 回滚已预备：`/root/rw/rule_agent/backup_20261223_ml_live/` 5 文件备份 + 运行时开关 `RULE_ABSTAIN` / `RULE_VALUE_HEAD` / `RULE_STRATEGY` / `RULE_BELIEF` / `RULE_MECHANISM`；
  - 待办：观察 2–3 轮新池、value 头累积到 5k–10k 行后复评、按联赛 tag 分组切分复核、基准战阶段 2/3 完成后重做 `@main` 对照。

### 5.2 与 R0–R5 的映射（`[IN]`，仅调研建议）

1. **R0 不必从零建测量**：联赛已有 `benchmark.jsonl`、`pool_main/pool_value.jsonl`、逐挑战者 metrics 与 parity 测试；R0 立项应先做只读代码/数据审阅，把这些现成指标与 `rule_router` 在线触发率/fallback 率/滞回统计合并成统一基线，并补齐 HANDOFF 指出的"混合窗口"口径问题。
2. **R1 与已部署的 GBDT/阈值调优分开**：第五十五轮的 GBDT、弃权阈值 `RULE_ABSTAIN_P`、value AUC 门控属于已落地的模型/门控变更（其审批与验收以对应工作流记录为准，本次未审计）；本报告 R1 指**手写 `score_rules` 数值参数**的黑盒优化，二者不要混为一个变更。
3. **R2 仍有空位**：弃权门控是确定性置信阈值，不是 contextual bandit；显式战略状态机 v2 是 FSM 结构，也不是 OPS-DeMo 式在线切换检测。bandit/误差驱动切换若立项仍应先 shadow，并复用联赛的双边对称对战与分组切分纪律。
4. **R3 与现有树联赛互补**：GBDT 从对局池学分类/胜率，不等于从全量严格门 replay 做无监督战术/对手模式挖掘（SAT-RTS 聚类多标签、HMM/贝叶斯建造树）；后者产出的是可解释候选规则/对手特征，进入联赛或 `route.md` 前仍需人工与 Reviewer 审批。
5. **R5 可复用现有资产**：parity 测试、`test_layers.py`、备份目录与环境变量开关已是准入/回滚雏形；缺的是固定 replay 回归 + checksum/质量门联动、held-out 对手池置信区间报告与版本化 `route.md`/模型目录的统一准入清单。
6. 树模型/状态机若进一步替代 `rule_router` 主路由，仍属架构/语义变更，必须走完整 workflow 并保留 `rule_router` 回退开关（AGENTS.md §4.6）。

### 5.3 未核实项 `[UN]`

- 本报告撰写时未逐行审计 `/root/rw/rule_agent/` 与线上 `strategy.py`，第五十五轮代码、systemd 单元 `rw-rule-league` 与当前运行状态以服务器实测和后续轮次 HANDOFF 为准；R0 立项第一步应为只读审阅与复跑现有测试，而非引用本文数字下结论。

---

## 6. 局限性与未验证项

1. 八篇中 SCBT（机器人/无人机）、神经进化、程序合成等来自相邻领域，**迁移性为 `[IN]`**；所有论文自称数字（97% 成功率、0.55→0.97、时间减半等）均为 `[UN]`，不得作为本项目收益承诺。
2. arXiv:2606.30090（SAT-RTS，37 页）与 arXiv:2510.18395（MASMP，在 002 报告）本次仅做到摘要/元数据级引用：两篇 PDF 原件均已完整下载并归档（见 002 附录 B，MD5 可核验），但未逐页精读，具体实验细节与数字引用前应对照归档 PDF 全文复核。
3. 本报告未对 `/root/rw/rule_agent/` 与 `strategy.py` 做逐行代码审计；§1 缺口描述是基于 AGENTS.md 与文件名的推断，R0 必须以实测计数器与代码为准。
4. 本报告不构成对任何正在运行的采集/训练/站点进程的操作授权；服务器磁盘剩余约 14G（2026-12-23 侦察 `[CC]`），论文归档体积受控，不向服务器上传其他杂物。

---

## 附录 A. 本专题 8 篇 arXiv 论文（ID 与归档文件名）

| # | arXiv ID | 归档文件名前缀 | 主题 |
|---:|---|---|---|
| 1 | 2610.25455 | `arxiv_2610_25455_SCBT-2026-self-crystallizing-behavior-trees.pdf` | 自结晶 BT、三阶段准入、CMA-ES + bandit |
| 2 | 2405.05431 | `arxiv_2405_05431_Moraes-2024-programmatic-policy-semantic-spaces.pdf` | 语义空间程序搜索（MicroRTS） |
| 3 | 2609.24025 | `arxiv_2609_24025_Gumin-2026-programmatic-policy-search-reactive-behaviors.pdf` | DSL 反应式行为程序合成 |
| 4 | 2606.30090 | `arxiv_2606_30090_SAT-RTS-2026-state-action-tactical-analysis.pdf` | 状态—动作战术分析/聚类 |
| 5 | 2610.11663 | `arxiv_2610_11663_Leenders-2026-bandit-strategy-selection-command-conditioned.pdf` | Bandit 战略命令选择 |
| 6 | 2406.06500 | `arxiv_2406_06500_Mridul-2024-OPS-DeMo-opponent-strategy-switch-detection.pdf` | 对手策略切换检测 |
| 7 | 2506.10384 | `arxiv_2506_10384_OConnor-2025-NeuroPAL-neuroevolution-macro.pdf` | NEAT + 随时学习 |
| 8 | 2109.13050 | `arxiv_2109_13050_CMAES-2021-learning-BT-parameters.pdf` | CMA-ES 调 BT 参数 |

实际下载字节/MD5/成功状态以 `RESEARCH-20261223-002` 附录 B 合并的 `download_manifest.json` 为准；下载失败者仅保留 arXiv URL：`https://arxiv.org/abs/<ID>`。
