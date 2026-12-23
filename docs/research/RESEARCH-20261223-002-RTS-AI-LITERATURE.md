# RESEARCH-20261223-002 — RTS 游戏 AI 文献调研：经典五篇精读与 2025–2026 前沿全景

| 字段 | 值 |
|------|-----|
| **document_id** | `RESEARCH-20261223-002` |
| **version** | `v1.0` |
| **status** | `ACTIVE` |
| **created_at** | 2026-12-23（Asia/Shanghai） |
| **owner** | PM + Engineer（文献调研与归档任务 `T-20261223-DOCS-001`） |
| **关联文档** | `RESEARCH-20261221-001-RUSTEDWARFARE-BASE-ENGINE.md`、`RESEARCH-20261223-003-RULES-LAYER-OPTIMIZATION.md` |
| **论文原件** | 公司服 `189.24.93.63:/root/rw/RustedStrata/docs/research/papers/2026-12-23/` |

> 证据分级沿用 AGENTS.md：`[CC]` 可核验事实（论文原文、本地文件 MD5、命令输出）；`[CT]` 可核验测试结果；`[IN]` 推断；`[UN]` 未核实。
> 本报告所有"论文声称"类内容，除非标注为 `[CC]`（已在 PDF 原文逐字/逐表核对），其余为调研笔记级转述，引用时请回查原件。

---

## 0. 执行摘要

1. **2003→2026 年主线高度连续** `[IN]`：RTS AI 的核心矛盾始终是"巨大状态/动作空间 × 实时决策 × 部分可观测 × 长程分层"。二十年的方法迁移路径为：脚本/规划（ORTS、EISBot ABL）→ 无监督/监督学习（HMM、贝叶斯建造树、演示模仿）→ 深度 RL 与大规模模仿（AlphaStar）→ **2025–2026 的 LLM 分层多智能体 + 技能参数化 + 离线经验闭环 + 规则/树结构再发现**。
2. **经典文献的三个评判在今天仍成立** `[CC]`：① Buro（2003）批评游戏 AI"不会从经验学习"；② Ontañón 等（2013）指出最强脚本 bot 仅业余 D~D+ 段位，且不会自创战术、无跨局积累；③ Weber 等（EISBot 2011）证明"不作弊、人类粒度"的反应式规划 bot 在 ICCup 真人梯只有 **32% 胜率、1063 分、D 级**，而其对内置/AIIDE bot 胜率高达 78%——**离线 bot 间成绩与真人/held-out 对手成绩严重不可外推**。
3. **2025–2026 前沿与本项目三层架构同构** `[IN]`：STRATA 的战略/后勤/战术三 Agent + 局后 Review 经验卡、PLAP 的参数化技能元组 + LLM Planner/Executor、HIMA 的 LLM 元控制器 + 专家模仿 Agent、TacticCraft 的冻结策略 + 战术 adapter，均印证"**LLM 不直出低层毫秒动作，时间尺度分离，规则/技能作为接地层，赛后经验形成闭环**"。
4. **本项目差异化资产** `[IN]`：官方 RW 1.15 Headless + 逐帧 checksum/质量严格门（`quality.ok ∧ checksum.passed`，永不放宽）、519 局权威 replay 与 8,058 个原始 `.replay`、中文 11 技能库 + `rule_router` 可审计路由、15 项 eval gates。文献中的学习型方法普遍缺少这种**逐帧保真验收与分组切分纪律**。
5. **归档范围** `[CC]`：用户上传的 5 篇经典 PDF（去重后 5 个唯一文件，重复副本 1 个）+ 调研引用的 18 篇 arXiv 论文（下载结果以附录 B 的 manifest 为准；失败项保留 URL，不伪造文件）。全部只新增到远端 `docs/research/`，**不 git commit、不改动任何代码与数据集**。

---

## 1. 调研范围、方法与来源

### 1.1 三轮调研的由来

| 轮次 | 主题 | 产物 |
|------|------|------|
| 第一轮 | RTS 游戏 AI 全景：2025–2026 arXiv 前沿 + 历史锚点 | 本报告 §3 |
| 第二轮 | 用户上传 5 篇经典 PDF 全文精读 | 本报告 §2 |
| 第三轮 | Rules 层算法优化专题（8 篇 + R0–R5 路线） | `RESEARCH-20261223-003` |

### 1.2 检索与取证方法

- 学术检索：Google Scholar 因反爬返回空（引用数 `[UN]`，未采用）；改用 arXiv API（`http://export.arxiv.org/api/query`）按标题/主题检索并核对 ID、版本、摘要。
- 全文获取：arXiv PDF 经本机代理 `http://127.0.0.1:7897` 顺序下载，校验 `%PDF` 魔数与字节数；经典 PDF 用 `pypdf`（临时安装于 `%TEMP%\pylibs`）提取文本后精读。
- 关键数字回查：EISBot 32%/1063 分、HMM 的 331 局与 AUC、综述的复杂度估计与 AIIDE 2011 胜率表、ORTS 25 updates/s 等均已在本地提取文本中用关键词定位复核，标注 `[CC]`。
- 预印本时效性：arXiv ID 前缀 `2609/2610/2606` 对应 2026 年月份，部分为在投/预印本，**未经同行评审**，其自称胜率/成功率一律按 `[UN]` 或"论文声称"处理。

---

## 2. 经典文献精读（用户上传五篇）

### 2.1 Buro (2003)《Real-Time Strategy Games: A New AI Research Challenge》（IJCAI-03，2 页 poster）

- 原件：`RTS-ijcai03.pdf`（36,583 B，MD5 `8ece404817fb94c073c5ba4c3f89058b`）。
- **RTS 六大研究挑战** `[CC]`：
  1. 资源管理（采集/扩张/消耗的实时优化）；
  2. 战争迷雾下的不确定性决策；
  3. 时空推理（地形、阵型、路径与时间窗口）；
  4. 多单位协作；
  5. 对手建模与学习——原文明确批评"现有多数 RTS AI 系统的缺点是**不能从经验中学习**，人类只需几局就能发现并利用对手弱点，而当前机器学习方法不足"；
  6. 对抗式实时规划：因决策时间严格受限，必须做搜索空间抽象、分层规划与机器学习，经典 alpha-beta 不能直接套用。
- **ORTS 环境** `[CC]`：服务器权威（hack-free）、只向玩家发送其可见信息、开放协议；仿真速率 **25 updates/sec**，Athlon 1GHz 机器可模拟约 **1000 个对象**；定位是供 AI/人类实验的开放研究平台。
- **对本项目的意义** `[IN]`：
  - "服务器只发可见信息"与 RW Headless 采集的迷雾快照口径一致——训练特征不得包含敌方未可见信息（AGENTS.md 证据分级与视角正确性门 `MAX_WRONG_VIEW_PCT=5.0` 是同一原则的工程化）。
  - 二十三年前指出的"不会跨局学习"正是本项目 DNN + 规则联赛 + 赛后复盘闭环要解决的核心问题；STRATA Review Agent（§3.1）是该命题在 2026 年的最新回应之一。

### 2.2 Ontañón 等 (2013)《A Survey of Real-Time Strategy Game AI Research and Applications in StarCraft》（TCIAIG）

- 原件：`survey.pdf`（1,040,678 B，MD5 `87f73e6bf29fea59142e8ba8e1bb3152`）。
- **复杂度量化** `[CC]`（PDF 提取文本中上标丢失，此处恢复为幂）：
  - 典型地图 128×128 位置 × 400 单位：`16384^400 ≈ 10^1685` 种仅考虑位置的组合；
  - 保守估计每单位每帧约 10 个动作，分支因子 `b ∈ [10^50, 10^200]`（仅单位、不含建筑技能）；
  - 典型对局 25 分钟 × 60 秒 × 24 fps，搜索深度 `d ≈ 36000`；
  - 24 fps 对应每 **≈42 ms** 一个逻辑帧，即智能体的决策周期时间预算约为 42 ms/帧——朴素博弈树搜索在该预算与 `10^50–10^200` 分支因子下不可行。
- **学习三分法** `[CC]`：
  - **Prior learning**（对局前：从 replay/知识库学先验模型，如建造顺序、战术）；
  - **In-game learning**（对局内：在线对手建模、策略切换检测、动态调整）；
  - **Inter-game learning**（跨对局：积累联赛/历史经验改进策略）——当时最弱、也是 Buro 批评点的延续。
- **AIIDE 2011 竞赛前五名胜率** `[CC]`：Skynet 88.9%、UAlbertaBot 79.4%、AIUR 70.3%、ItayUndermind 65.8%、**EISBot 60.6%**。注意这是 bot 间循环赛成绩，与 §2.4 的真人梯成绩形成鲜明对照。
- **人类段位锚点** `[CC/IN]`：当时最强 bot 约为 iCCup D~D+（业余入门）；业余人类约 C+~B，职业 A−~A+。
- **综述列出的开放问题** `[CC]`：① 不会自创战术（tactic invention）；② 缺乏真正的跨局经验积累；③ 观察学习（从视频/直播）不成熟；④ 多尺度（微观操作—战术—战略）集成不足；⑤ 领域知识的自动挖掘。
- **对本项目的意义** `[IN]`：本项目的数据分层（replay 指令流 = prior/inter-game 学习素材；在线态势 = in-game；checksum 严格门 = 保真前提）与该三分法可直接对齐；多尺度集成对应六维能力阶梯 L1–L6 与三层架构主责划分。

### 2.3 Robertson & Watson (2014)《A Review of Real-Time Strategy Game AI》（AI Magazine 35(4), pp. 75–104，30 页）

- 原件：`2478-Article Text-4585-1-10-20141213.pdf`（1,344,617 B，MD5 `387012d77ebd7e89f8d8a223edef9da4`；下载目录中 `... (1).pdf` 为同一文件的重复副本，MD5 完全相同，**只归档一次**）。
- 四大板块 `[CC/IN]`：
  1. **战术层（Tactics）**：微操、编队、局部战斗；方法含 RL 的状态/动作抽象、UCT/蒙特卡洛（如 Balla & Fern 2009 的战术 MCTS）、基于案例的规划（CBP）、神经进化。
  2. **战略层（Strategy）**：建造顺序、经济与科技树、高层攻防；方法含分层规划、目标驱动行为（GDA）、CBP 与对手建模。
  3. **计划识别（Plan Recognition）**：从观测序列推断对手意图/建造树，是战争迷雾下决策的前提；HMM、贝叶斯模型与案例推理是主要工具。
  4. **学习（Learning）**：演示学习、观察学习、强化学习与进化方法的汇总。
- **作者给出的三个未来方向** `[CC/IN]`：
  1. **拟人性（human-like play）**：以人类方式处理信息与 APM 约束，而非作弊式全图；
  2. **多尺度 AI（multi-scale AI）**：打通微操—战术—战略的时间/抽象层级；
  3. **协作（coordination/team play）**：多智能体与人类—AI 协作；
  并呼吁建立**标准化评测基准**（统一地图、对手池、指标与统计报告）。
- **趋势判断** `[IN]`：2014 年文献已观察到研究重心从纯脚本/搜索转向机器学习、演示学习与不确定性推理——这一趋势在 AlphaStar（2019）与 2025–2026 LLM 分层架构中成为主流。
- **对本项目的意义** `[IN]`：其"标准化评测"呼吁对应本项目 15 项 eval gates 与按 replay 分组的 test split（252 个 replay）；"拟人性"对应 EISBot 的人类粒度原则与本项目"不依赖引擎外特权信息"的采集纪律。

### 2.4 Weber 等 (2011)《Building Human-Level AI for Real-Time Strategy Games》（EISBot，AIIDE 2011 / pp. 329–336）

- 原件：`4209-17783-1-PB.pdf`（1,278,865 B，MD5 `d32fa9a26511d62299e95376068088eb`）。
- **架构** `[CC]`：
  - 基于 **ABL（A Behavior Language）** 的反应式规划器：行为树式的并发目标、管理器（manager）与串行化步骤；
  - 能力域 manager 覆盖经济、建造、军事等；外部组件含基于案例的规划（CBR）、机器学习模型与粒子滤波对手模型；
  - **黑板（blackboard）工作记忆** 统一共享态势；支持目标的创建、挂起（suspend）与恢复（resume）。
- **人类粒度原则（human-level constraints）** `[CC]`：
  - 不使用人类玩家不可见的隐藏状态（不作弊）；
  - 动作集与人类 UI 粒度一致（不下发引擎底层原子指令）；
  - 受 APM 与注意力约束。
- **资源竞争的横切性** `[CC]`：经济/建造/军事目标并发共享同一资源池，不能由单一 manager 独占决策，需要显式的目标协调与优先级仲裁——与本项目"经济部长/军事部长错峰交替 + rule_router 候选仲裁"在问题结构上同构 `[IN]`。
- **评测结果（最重要的前车之鉴）** `[CC]`：
  - 在 **ICCup 天梯对真人进行 250 局**：平均胜率 **32%**，得分 **1063**，超过梯上 **33%** 玩家，定级 **D（业余）**；
  - 同期对手平均分为 **1205**，标准差 **1660**（原文如此；该 SD 相对均值异常大，可能含天梯刷分/数据噪声，标注 `[UN]`，引用时不要直接当稳健总体参数）；
  - 而此前对内置 AI 与 AIIDE 2010 bot 的胜率约 **78%**。
- **作者自述未来工作** `[CC]`：MCTS 微操、用屏幕 CV 替代直读游戏状态（更贴近人类感知）、显式 APM 限制；并指出单局/单天梯分数不足以评估适应性，需要多对手、跨时段评测。
- **对本项目的意义** `[IN]`：
  1. **评测口径警告（直接适用于本项目）**：离线 eval gates、bot 联赛胜率不能替代 held-out 多样对手与真人/准真人评测；报告必须分开列离线代理指标与在线/联赛胜率（见 `RESEARCH-20261223-003` 纪律节）。
  2. EISBot 的"黑板 + 多 manager + 目标挂起恢复"可作为本项目 LLM 双部长 + IntentEnvelope 账本的历史对照设计，但其 ABL 是硬编码反应式规划，本项目差异在于候选由数据/规则共同决定、LLM 仅在候选内选择且全程审计。

### 2.5 Dereszynski 等 (2011)《Learning Probabilistic Behavior Models in Real-Time Strategy Games》（HMM 行为模型，AIIDE 2011 / pp. 20–25）

- 原件：`4073-17620-1-PB.pdf`（569,096 B，MD5 `b60eaf83198a1e601c84c0da52549071`）。
- **数据** `[CC]`：从 TeamLiquid 与 GosuGamers 收集 **331 局专家级 Protoss vs. Terran replay**（注意：不是全种族；早期综述常引为 331 局专家局）。
- **特征与模型** `[CC]`：
  - 只取前 **7 分钟**，切成 **14 个 30 秒窗口**；
  - 每个观测是二值向量：该窗口内是否生产/建造了某类单位或建筑（剔除常量特征 Probe、Pylon）；
  - **K 状态隐马尔可夫模型**：Bernoulli 发射分布（二值观测）+ multinomial 状态转移；
  - 对 `K=18/21/24/27/30` 做五折 **block CV**（按对局分块，避免同局泄漏——与本项目 group split 同原则），对数似然无显著差异；因 K=30 的状态最贴合领域专家直觉（可解释性），最终选 **K=30** 并在全部 331 局上重拟合。
- **定性发现** `[CC]`：无监督学出可解释战术簇，例如 Reaver 空投序列 `State15 → State14 → State19`、Dark Templar 速攻簇；Viterbi 解码可识别对局轨迹，状态对数似然可做异常局/新颖策略检测。
- **定量预测** `[CC]`：预测 `P(Reaver 在第 6/7/8 个时间片出现 | 截至第 5/6/7 片观测)` 的 AUC 分别为 **.645 / .739 / .782**（即观测窗口越长、越临近事件，预测越准；并非三个独立任务的通用 AUC）；在阈值 `ψ=0.2` 时 TPR=.725、FPR=.272。
- **弱点（原文与复核）** `[CC/IN]`：Dark Templar 相关状态自转移概率过高（状态"黏住"）；仅覆盖前 7 分钟与 Protoss 为主的数据；窗口二值化丢失数量/时序细节。
- **对本项目的意义** `[IN]`：
  1. 是"Prior/Inter-game 学习"的轻量可解释 baseline，可作为对手特征头的候选（R3 路线引用，见 003 文档）；
  2. block CV 与本项目"按 replay 分组、绝不 random split"红线一致，说明 2011 年的严谨工作已在使用对局级分块；
  3. 其"可解释性驱动选 K"提示：规则/模型结构上线前需要领域专家（人类）可读审批，而非只看似然。

---

## 3. 2025–2026 前沿调研（10 篇 arXiv + AlphaStar 锚点）

> 下列 10 篇 arXiv 原件均在本次下载清单内（ID 与文件名见附录 B）；"自称结果"均为论文报告值 `[UN]`，本报告未复现实验。

### 3.1 STRATA（arXiv:2609.38881，2026-09，北航/清华/中科院，红色警戒场景）

- **架构**（论文声称）：局内三个角色 Agent 按"信息范围—决策权—更新频率"分离——**SA 战略 Agent / LA 后勤 Agent / TA 战术 Agent**；局后 **Review Agent** 用后续对局证据验证或反证既有经验，压缩成结构化"经验卡（experience card）"回灌。
- **自称结果** `[UN]`：16 张经验卡，固定场景胜率从约 30% 提升到 100%；样本量、置信区间与对手多样性未充分披露，按小样本演示看待。
- **与本项目关系** `[IN]`：
  - 三权分立与本项目"LLM 经济/军事双部长 + rule_router + DNN 先验"的分工同构，可作为职责边界设计的文献佐证（但不构成变更架构的批准）；
  - Review Agent 的"经验必须被后续证据验证/反证才保留"对应本项目 HANDOFF/IMP/REVIEW 文档链与 eval gates——经验入库需要证据与审批，不能让 LLM 自述直接成为规则。

### 3.2 PLAP（arXiv:2509.13127，IJCNN 2025，开源 `github.com/AI-Research-TeamX/PLAP`）

- **核心**：参数化技能元组 `(π_i 策略, Θ_i 参数空间, I_i 前置条件, β_i 终止条件)`，形式上是参数化 MDP（PAMDP）；**LLM Planner** 选技能与参数，**Executor** 执行；每 `k=100` 游戏步重规划一次（时间尺度分离的明确数值）。
- **自称结果** `[UN]`：GPT-4o 零样本超过 80% 的基线；Qwen2-72B few-shot 超过顶级脚本 bot CoacAI；论文诚实报告 few-shot 不总是优于零样本。
- **与本项目关系** `[IN]`：技能元组的 `I_i/β_i` 与本项目 `skills/*/route.md` 的 `trigger`、动作作用域、`99_fallback` 高度对应；`Θ_i` 参数化为 `score_rules` 权重阈值的自动调优（R1）提供了形式化词汇。开源代码许可证与可复用性 `[UN]`，借鉴前需人工核查 LICENSE。

### 3.3 MASMP（arXiv:2510.18395，2025，在投预印本）

- **核心**：用 prompt 让 LLM 模拟 FSM/行为树结构，外加轻量跨周期记忆变量，实现多智能体策略记忆。
- **自称结果** `[UN]`：StarCraft II 最难 Lv7 内置 AI 上约 60% 胜率（基线 0%）；样本量、对局数与显著性未披露。
- **与本项目关系** `[IN]`：提示词模拟 FSM/BT 可作为**冷启动原型**，但不应替代确定性规则层——本项目规则路由是可测试、可 diff、可回归的代码，prompt 状态机不可审计、难回归。下载时该 PDF 三次 IncompleteRead（见附录 B），结论仅基于摘要 `[UN]`。

### 3.4 HIMA（arXiv:2508.06042，COLM 2025）

- **核心**：LLM 作为战略元控制器（society-of-mind），编排多个经专家演示模仿训练的特化 Agent；发布 **TEXTSCII-ALL** 全种族对抗测试床（文本化 SC2 接口）。
- **与本项目关系** `[IN]`：支持"LLM 做选择/规划、特化策略网络做执行"的分层方向；其文本接口与本项目官方引擎结构化快照路线不同，不可直接混用，但其全种族 held-out 评测设计值得参考。

### 3.5 TacticCraft（arXiv:2507.15618，2025，腾讯 AI Lab 痕迹 `[IN]`）

- **核心**：冻结预训练 DI-Star 策略，在每个动作头挂载战术张量条件 adapter，用 KL 约束防止核心操作能力退化；调节侵略性/扩张/科技偏好等战术条件。
- **与本项目关系** `[IN]`：为"**冻结 DNN 主干 + 轻量条件化适配层 + KL/正则保护**"提供文献先例，对应本项目 DNN v1 后续若做战术风格条件输入时的安全范式；当前不构成立项。

### 3.6 HRL-IM/CBS（arXiv:2606.30092，2026-06，23 页）

- **核心**：影响图（influence map）哈希为紧凑十六进制码并聚类，脚本化局部编队（cluster-based scripts），分层多 Q 表；在 6 个非对称场景与深度 RL 对比，自称样本效率与可解释性占优。
- **与本项目关系** `[IN]`：影响图特征 + 聚类脚本是 Rules 层 R3"从数据挖掘可解释战术标签"的候选技术；其非对称小场景结论不能外推到完整 RW 对局。

### 3.7 Kozik (2021)《Parameterized Behavior Trees for Playstyle Imitation》（arXiv:2111.12144）

- **核心**：固定 BT 拓扑，在混合离散—连续空间同时优化树结构选择与节点参数，最小化人类对局与 BT 对局之间的自定义"玩法距离"。
- **与本项目关系** `[IN]`：为"规则结构（拓扑）+ 阈值参数"分层优化提供直接方法学：先固定结构调参数（R1，低风险），再谈结构搜索（R4，高风险）；玩法距离可作为离线代理指标，但必须与在线胜率分开报告。

### 3.8 Shih 等 (2022)《Conditional Imitation Learning for Multiagent/Ad Hoc Teamwork》（Stanford，HRI 2022，arXiv:2201.01448）

- **核心**：搭档策略差异可用低秩子空间（张量分解）表示；测试时在线插值以适配新搭档/对手；Hanabi/Overcooked 真人实验。
- **与本项目关系** `[IN]`：为"对手/盟友风格条件向量 + 低秩适配"提供依据，长期可用于 DNN 对手条件头；短期优先级低于数据保真与规则基线。

### 3.9 Synnaeve & Bessière (2011) RTS 计划识别贝叶斯模型（arXiv:1111.3735；具体发表场所本次未回查 `[UN]`）

- **核心**：从 replay 无监督学习 StarCraft 建造树的贝叶斯模型，预测玩家建造/科技参数与开局意图。
- **与本项目关系** `[IN]`：与 §2.5 HMM 同为轻量对手建模经典，可作为 R3 对手特征挖掘的对照 baseline；本项目 519 局 replay 规模更大，但必须先过严格门并按 group split 评估。

### 3.10 Li 等 (2025)《Multi-Agent Reinforcement Learning in Video Games: A Survey》（IEEE Transactions on Games，DOI 10.1109/TG.2025.3588809，arXiv:2509.03682）

- **核心**：总结 MARL 五大挑战——非平稳性、部分可观测、稀疏奖励、多智能体信用分配/协作、可扩展性；给出游戏复杂度估计方法与研究地图。
- **与本项目关系** `[IN]`：本项目当前以 BC + 规则 + LLM 为主、RL 为远期可选项；该综述可作为未来 RL 立项时的风险清单（尤其稀疏奖励与非平稳），不支持现在直接上多智能体 RL。

### 3.11 历史锚点：AlphaStar（Vinyals et al., Nature 2019）

- 来源 `[CC]`：Nature 2019 论文《Grandmaster level in StarCraft II using multi-agent reinforcement learning》；公开镜像 `https://gwern.net/doc/reinforcement-learning/model-free/alphastar/2019-vinyals.pdf`；DeepMind 官方博客 `https://deepmind.google/blog/alphastar-grandmaster-level-in-starcraft-ii-using-multi-agent-reinforcement-learning/`。本次**未下载该 PDF**（归档范围为用户 5 篇 + 18 个 arXiv ID），仅记录链接。
- **可核验要点（WebSearch 核实）**：
  - 在 Battle.net 公开梯达到超过 **99.8%** 的人类玩家，三族均获 Grandmaster 段位；
  - 网络：self-attention + scatter 实体编码 + 深层 LSTM + 自回归策略头 + recurrent pointer network；
  - 策略条件化于人类统计量 **z**（如建造顺序等全局特征），z 由 replay 学习；
  - 训练范式：人类 replay 监督学习冷启动 → 多智能体 RL（League 自博弈 + PFSP 优先级虚构对局），RL 目标中保留贴近 SL 策略的约束以防策略退化；
  - 算力（论文/官方披露口径）：约 32 块第三代 TPU 量级 × 44 天、近 900 个 player/agent 并发——**不可作为本项目算力预算参照** `[IN]`。
- **对本项目的意义** `[IN]`：
  1. "人类 replay 监督冷启动 → 受限策略改进"与本项目当前 BC 路线一致，验证了先做高质量 BC 再谈 RL 的次序；
  2. 条件变量 z（建造/风格统计量）与本项目全局特征、规则层对手建模可结合；
  3. League/PFSP 是规则/策略版本联赛（远端第五十二轮"规则层决策树联赛"）的方法论远亲，但本项目联赛目的是**规则候选离线评测**，不是 RL 自博弈，二者不可混称。

---

## 4. 跨研究综合：2003–2026 的不变量与新共识

### 4.1 二十年未变的结构性约束 `[IN，由 §2 全部文献 + §3 交叉支持]`

1. **决策必须分层、多尺度**：从 ORTS 抽象规划、EISBot manager/ABL，到 STRATA 三 Agent、PLAP 技能元组、HIMA 元控制器，低层毫秒反应与高层分钟级规划始终分离。
2. **战争迷雾与人类粒度**：只使用可见信息、动作粒度对齐人类 UI，是评测"拟人性"而非作弊强度的前提；本项目 checksum/视角门与快照口径是同一红线的工程实现。
3. **从经验学习是长期短板**：Buro 2003 的批评 → Ontañón 2013 的"无跨局积累" → 2026 年 STRATA Review Agent 经验卡、OPS-DeMo 策略切换检测，命题延续至今。
4. **离线成绩不可外推**：EISBot 对 bot 78% vs 对真人 32% 是最直接的实证教训；held-out 多样对手、置信区间与分组切分是评测底线。

### 4.2 2025–2026 的新共识 `[IN，基于 §3 预印本，证据等级低于 [CC]]`

1. **LLM 位于规划/选择/协调层，不直接输出全部低层动作**；执行由脚本、BT、参数化技能或冻结策略网络承担。
2. **技能/规则显式化、参数化、可审计**：前置条件、终止条件、参数空间与作用域成为标准结构（PLAP、SCBT、MASMP 从不同方向收敛）。
3. **赛后/局间经验闭环**：经验必须经过后续证据验证、回归测试与准入门槛才能入库（STRATA、SCBT 三阶段准入，详见 003 文档）。
4. **冻结大模型/预训练策略 + 轻量适配**成为降低退化风险的常见范式（TacticCraft、HIMA）。
5. **可解释结构（BT/规则/影响图/HMM）在样本效率与可审计性上回潮**，与深度方法形成混合架构而非被取代。

### 4.3 与 RustedStrata 现状的映射 `[IN]`

| 文献共识 | 本项目现状（AGENTS.md as-built） | 差距/机会（仅调研建议，非变更批准） |
|---|---|---|
| 时间尺度分层 | LLM 部长 1–2s 周期；DNN 命令级；规则路由每周期 | 明确各层更新频率与仲裁优先级的量化文档（架构变更需走 workflow） |
| 参数化技能元组 | 11 个七段式 `SKILL.md` + `route.md`（trigger/score_rules/reason） | 可补充显式"终止条件 β / 参数 Θ 范围"字段；R1 调参 |
| 赛后经验验证入库 | HANDOFF/IMP/REVIEW 文档链 + eval gates + 严格门 | 经验卡可结构化，但必须保留人类审批与证据字段 |
| 对手建模 | 全局特征含部分态势；无独立对手模型头 | R3 轻量 HMM/贝叶斯/策略切换检测，先 shadow |
| 离线/在线分开评测 | 15 项 eval gates、group split、checksum 严格门 | 联赛/影子/在线胜率分表报告，补置信区间与多对手池 |
| 人类粒度/不作弊 | 官方引擎快照 + 视角正确性门 | 持续保证特征不含未可见信息；新特征需过证据评审 |

---

## 5. 局限性与未验证项

1. `[UN]` Google Scholar 引用数未能获取（反爬），本报告不提供引用量排序；arXiv 预印本的自称胜率（STRATA 100%、MASMP 60%、Bandit 0.55→0.97 等）均未独立复现，样本量/显著性以原文为准。
2. `[UN]` 2026 年 arXiv ID（2606/2609/2610）极新，部分可能为投稿版本或后续被替换；归档 PDF 是 2026-12-23 当日下载版本，后续修订版未追踪。
3. `[UN]` PLAP、语义空间搜索等开源代码的 LICENSE、依赖与可复用性未逐一法律核查；默认只作方法参考，不拷贝代码入本仓库（与 RELAY-CN 调研同一纪律：无 LICENSE 默认保留所有权利）。
4. `[CC]` 五篇经典 PDF 的文本由 `pypdf` 自动提取，存在上标丢失、断词与双栏交错问题；关键数字已用关键词回查，但直接引用长段落时应对照 PDF 原件页码。
5. `[IN]` 本报告对本项目的建议均为调研层面的方向映射；任何代码、架构、训练超参或生产部署变更，必须按 AGENTS.md §4.1/§4.6 重新走 `ai-team-workflow`（PM→Architect→人类审批→Engineer→Reviewer）。

---

## 附录 A. 用户上传经典论文归档清单（`[CC]`，本地 MD5 实测 2026-12-23）

归档目录（远端）：`/root/rw/RustedStrata/docs/research/papers/2026-12-23/classics/`
本地来源：`c:\Users\admin\Downloads\`（保留原始文件名，未移动、未修改）；上传时在远端重命名为归档名。

| 归档文件名 | 原始文件名（Downloads） | 字节 | MD5 |
|---|---|---:|---|
| `Robertson-Watson-2014-A-Review-of-RTS-Game-AI.pdf` | `2478-Article Text-4585-1-10-20141213.pdf` | 1,344,617 | `387012d77ebd7e89f8d8a223edef9da4` |
| `Weber-2011-EISBot-Building-Human-Level-AI.pdf` | `4209-17783-1-PB.pdf` | 1,278,865 | `d32fa9a26511d62299e95376068088eb` |
| `Ontanon-2013-Survey-RTS-StarCraft-TCIAIG.pdf` | `survey.pdf` | 1,040,678 | `87f73e6bf29fea59142e8ba8e1bb3152` |
| `Buro-2003-RTS-New-AI-Research-Challenge-IJCAI.pdf` | `RTS-ijcai03.pdf` | 36,583 | `8ece404817fb94c073c5ba4c3f89058b` |
| `Dereszynski-2011-Learning-Probabilistic-Behavior-Models-HMM.pdf` | `4073-17620-1-PB.pdf` | 569,096 | `b60eaf83198a1e601c84c0da52549071` |

重复文件 `2478-Article Text-4585-1-10-20141213 (1).pdf` 与上表 Robertson-Watson 文件 MD5 完全相同（`387012d7...`，1,344,617 B），**不重复上传**。

## 附录 B. arXiv 论文归档清单

> 由 `%TEMP%\download_arxiv_curl.py`（系统 `curl.exe` 8.4.0 经本机代理顺序下载，5 次重试 + 断点续传）生成的 `%TEMP%\papers_dl\download_manifest.json` 自动填入；早前 urllib 版脚本因代理响应末尾 `IncompleteRead` 被弃用（其已完整下载的 4 篇经 `%PDF`/`%%EOF` 校验后作为缓存保留）。

| # | arXiv ID | 主题 slug | 远端归档文件（`papers/2026-12-23/arxiv/` 下） | 字节 | MD5 | 状态 |
|---:|---|---|---|---:|---|---|
| 1 | [2609.38881](https://arxiv.org/abs/2609.38881) | `STRATA-2026-role-aligned-tiered-agents` | `arxiv/arxiv_2609_38881_STRATA-2026-role-aligned-tiered-agents.pdf` | 1,260,332 | `479a4a2bca0fbb8e9c944473b74d0084` | 成功 |
| 2 | [2509.13127](https://arxiv.org/abs/2509.13127) | `PLAP-2025-parameterized-skills-LLM-planner` | `arxiv/arxiv_2509_13127_PLAP-2025-parameterized-skills-LLM-planner.pdf` | 4,333,388 | `55a9ed4d00e58237bc381a7d74d7d419` | 成功 |
| 3 | [2510.18395](https://arxiv.org/abs/2510.18395) | `MASMP-2025-memory-augmented-FSM-prompting` | `arxiv/arxiv_2510_18395_MASMP-2025-memory-augmented-FSM-prompting.pdf` | 18,462,269 | `0822a1696ccf23dc4ae26d20a6847735` | 成功 |
| 4 | [2508.06042](https://arxiv.org/abs/2508.06042) | `HIMA-2025-society-of-mind-RTS` | `arxiv/arxiv_2508_06042_HIMA-2025-society-of-mind-RTS.pdf` | 7,699,468 | `eb64cb500f17ea28c066fff63a20261a` | 成功 |
| 5 | [2507.15618](https://arxiv.org/abs/2507.15618) | `TacticCraft-2025-frozen-policy-tactic-adapters` | `arxiv/arxiv_2507_15618_TacticCraft-2025-frozen-policy-tactic-adapters.pdf` | 6,017,539 | `881634032e252eee06cc46d9f7b7f29e` | 成功 |
| 6 | [2606.30092](https://arxiv.org/abs/2606.30092) | `HRL-IM-CBS-2026-influence-maps-cluster-scripts` | `arxiv/arxiv_2606_30092_HRL-IM-CBS-2026-influence-maps-cluster-scripts.pdf` | 32,787,191 | `38bc435a5dac09cdee18cd156333562b` | 成功 |
| 7 | [2111.12144](https://arxiv.org/abs/2111.12144) | `Kozik-2021-parameterized-BT-playstyle-imitation` | `arxiv/arxiv_2111_12144_Kozik-2021-parameterized-BT-playstyle-imitation.pdf` | 1,881,879 | `25be8e6791027059301ecb435eca5e25` | 成功 |
| 8 | [2201.01448](https://arxiv.org/abs/2201.01448) | `Shih-2022-conditional-imitation-multiagent` | `arxiv/arxiv_2201_01448_Shih-2022-conditional-imitation-multiagent.pdf` | 2,520,841 | `f0c8d8c850fde4ace360ff94c2c8f152` | 成功 |
| 9 | [1111.3735](https://arxiv.org/abs/1111.3735) | `Synnaeve-2011-bayesian-build-tree-prediction` | `arxiv/arxiv_1111_3735_Synnaeve-2011-bayesian-build-tree-prediction.pdf` | 434,636 | `150c8a782146a8c39d7ec84b42c91cf5` | 成功 |
| 10 | [2509.03682](https://arxiv.org/abs/2509.03682) | `Li-2025-MARL-video-games-survey` | `arxiv/arxiv_2509_03682_Li-2025-MARL-video-games-survey.pdf` | 1,699,688 | `893f141b207626c5cbab2ad3fbb6157a` | 成功 |
| 11 | [2610.25455](https://arxiv.org/abs/2610.25455) | `SCBT-2026-self-crystallizing-behavior-trees` | `arxiv/arxiv_2610_25455_SCBT-2026-self-crystallizing-behavior-trees.pdf` | 327,035 | `b3ec110b25340359d3ee6f5f9e4c4f71` | 成功 |
| 12 | [2405.05431](https://arxiv.org/abs/2405.05431) | `Moraes-2024-programmatic-policy-semantic-spaces` | `arxiv/arxiv_2405_05431_Moraes-2024-programmatic-policy-semantic-spaces.pdf` | 482,170 | `ca70f025c5abf542d8d5109e80edd05c` | 成功 |
| 13 | [2609.24025](https://arxiv.org/abs/2609.24025) | `Gumin-2026-programmatic-policy-search-reactive-behaviors` | `arxiv/arxiv_2609_24025_Gumin-2026-programmatic-policy-search-reactive-behaviors.pdf` | 4,762,080 | `a4ed4f9482c2e659df4bab5544439e3f` | 成功 |
| 14 | [2606.30090](https://arxiv.org/abs/2606.30090) | `SAT-RTS-2026-state-action-tactical-analysis` | `arxiv/arxiv_2606_30090_SAT-RTS-2026-state-action-tactical-analysis.pdf` | 34,608,101 | `15d03669783e4cd86f7c3dbb062e7536` | 成功 |
| 15 | [2610.11663](https://arxiv.org/abs/2610.11663) | `Leenders-2026-bandit-strategy-selection-command-conditioned` | `arxiv/arxiv_2610_11663_Leenders-2026-bandit-strategy-selection-command-conditioned.pdf` | 477,332 | `c173f93d73fc87ac9e5f27a43dc12f3d` | 成功 |
| 16 | [2406.06500](https://arxiv.org/abs/2406.06500) | `Mridul-2024-OPS-DeMo-opponent-strategy-switch-detection` | `arxiv/arxiv_2406_06500_Mridul-2024-OPS-DeMo-opponent-strategy-switch-detection.pdf` | 845,657 | `1b9098989f4ab0658e163cf90b209861` | 成功 |
| 17 | [2506.10384](https://arxiv.org/abs/2506.10384) | `OConnor-2025-NeuroPAL-neuroevolution-macro` | `arxiv/arxiv_2506_10384_OConnor-2025-NeuroPAL-neuroevolution-macro.pdf` | 4,205,350 | `59de6977e16b162d54c00bb4a7c4f357` | 成功 |
| 18 | [2109.13050](https://arxiv.org/abs/2109.13050) | `CMAES-2021-learning-BT-parameters` | `arxiv/arxiv_2109_13050_CMAES-2021-learning-BT-parameters.pdf` | 1,517,581 | `a3810363bbdc5770d2a08ce896d52d6b` | 成功 |

**下载汇总（`[CC]`，2026-12-23）**：成功 **18/18** 篇，合计 **118.6 MiB**（124,322,537 字节）；每篇均通过 `%PDF-` 文件头与 `%%EOF` 尾部校验，MD5 为本地归档文件实测值，上传后远端 `md5sum` 逐文件比对（验收输出见 HANDOFF 追加段与交付报告）。


## 附录 C. 主要参考链接

- AlphaStar Nature 2019 镜像 PDF：https://gwern.net/doc/reinforcement-learning/model-free/alphastar/2019-vinyals.pdf
- AlphaStar DeepMind 博客：https://deepmind.google/blog/alphastar-grandmaster-level-in-starcraft-ii-using-multi-agent-reinforcement-learning/
- PLAP 代码库：https://github.com/AI-Research-TeamX/PLAP
- 语义空间程序搜索代码：https://github.com/rubensolv/Library-Induced-Semantic-Spaces
- arXiv 检索入口：https://arxiv.org/
