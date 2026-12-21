# 架构设计文档：RTS 六维能力阶梯与三层侧重分工（2026-12-21）

- 文档编号：ARCH-20261221-001
- 状态：设计增补（仅文档，不改运行代码）
- 适用仓库：`/root/rw/RustedStrata`
- 关联文档：`ARCHITECTURE.md`、`README.md`、`docs/architecture/ARCH-20261209-003-SKILL-DECISION-LAYER.md`、`docs/architecture/ARCH-20261208-002-PLAYER-INTENT-LAYER.md`

## 1. 目的与核心判断

三层（Rule / DNN / LLM）按擅长领域互补协作，不按“谁独占哪一层决策/游戏接口”切分；同一决策允许多层共同参与、互相校验、按开关降级。本文新增一条**能力维度**上的侧重分工：

> RTS 能力由易到难分为六维：**机制 → 操作 → 运营 → 多线 → 博弈 → 意识**；三层按能力维度各有主责（侧重），主责 ≠ 独占。

核心判断：**机制交给 DNN，主要是 LLM 的意识不行、对铁锈战争不理解**。LLM 擅长语言级规划与取舍，但靠 prompt 塞规则/单位表既记不住也不可靠（幻觉、漏项、长上下文稀释）；DNN 可以直接从真实 replay/observe 数据把铁锈的打法规律内化成先验，为 LLM 的运营/多线/博弈/规划提供 grounded 的机制与局势信号。Rules 只保留确定性事实与安全边界，不再承担“怎么打”的主要知识来源。

## 2. 六维能力与三层侧重分工

| 难度 | 能力 | 侧重层（主责） | 含义 | 当前 as-built 落点 | 缺口/风险 |
|---|---|---|---|---|---|
| L1 易 | **机制**（怎么打） | **DNN 主责**；Rules 保留确定性事实；LLM 不背 | 深入理解铁锈战争实际机制：什么单位有用、单位克制关系、地图特性、时间与帧不对齐 | 机制知识散落在 `skills/_shared/mechanics_table.json`、`skills/*/route.md`、`opening_plan.py`、`docs/knowledge/铁锈战争终极知识文档.md`；DNN v1 的 8 类动作 BC + 弱意图头是机制层第一步；609 维 MLP 动作先验同层 | 机制知识目前主要由 Rules/文档承担；DNN 尚无独立 value/胜率/威胁头；数据须带玩家动作流 |
| L2 | 操作（微操/技术） | **DNN** | 走位、集火、拉扯、姿态、撤退时机等毫秒级执行 | DNN v1 为命令级 8 类动作（move/attack_move/attack_unit/build/train/upgrade/repair/noop）；LLM 周期 1–2s，做不了毫秒级微操 | 单位级微操策略尚未覆盖；需 Rules 提供确定性微操原语或 DNN 新增单位级策略头 |
| L3 | 运营（局部/战术） | **LLM** | 开局路线、扩张、生产配比、科技路径、攻防姿态选择 | `skills/` 11 个业务 Skill + `rule_router` 候选 + 经济/军事双部长 | 与 DNN v1 弱意图头（开矿扩张/建厂扩容/产兵补员/侦察/正面进攻/破袭/防守/科技升级）存在语义重叠；明确 DNN 意图头只作先验特征，运营决策权在 LLM |
| L4 | 多线 | **LLM/DNN/Rules** | 多战线、多 actor 并行与取舍 | rule_router actor 级互斥/叠加、双部长、`B11_LLM_ADAPTIVE_SLEEP` 与排程 handoff | 三层分工需固化：LLM 定战线意图与取舍，DNN 做逐帧候选/紧迫度打分，Rules 做调度/优先级/actor 分配 |
| L5 | 博弈（心理/外交） | **LLM** | 佯攻、诱骗、节奏欺诈、外交 | 无显式实现；melee 有外交层研究记录 | SDK 无 chat 通道，外交受能力边界约束；1v1 实际可做的是心理博弈/节奏欺诈，需标注证据等级 |
| L6 难 | 意识（宏观/战略） | **LLM/DNN/Rules** | 全局局势判断、长期规划、转型、胜率 | LLM 负责战略理解与规划；Rules 有 `opening_plan.py`、`HOPELESS_RATIO` 等先验；DNN 目前只有动作类型先验（609 维 MLP） | DNN 缺 value/胜率/长期价值头；当前 BC 只学动作与弱意图，不能独立承担“意识”中的长期评估 |

## 3. 机制层细化（DNN 主责）

### 3.1 机制四要素（铁锈实际）

1. **什么单位有用**：无引擎生产来源单位（如 `helicopter/airShip/megaTank/tankDestroyer/supplyDepot/fogRevealer` 等）、空菜单（`airFactory T1`）、`builderShip` 可造陆建、升级价算法（`T2=price+c(2)`、`T3=price+c(2)+c(2)`，extractor T3 实际 3100）、credits 入队全额扣款且不足静默失败等 `[CC]/[CT]`。
2. **单位克制关系**：`mechGun≥2` 对两栖喷气机/猛犸/闪电塔；heavyTank/猛犸 对导弹坦克（2500/340 射程/80 伤）；flamethrower 对 T1 炮塔；敌空军需防空塔；隔海需战列舰/炮艇/海厂；scout 不参战；防空不跟主力等于白造；火炮与坦克不同排；火力门（机甲≥4 或武直≥3 才斩首）`[CC]/[CT]`。
3. **地图特性**：地图尺寸/坐标（常见 110×110×20px，冰岛 2900×2900、7 矿、6 连通域）、地形字符（陆/水/桥/岩浆/崖/高崖/空）、矿点位置与数量、出生点与连通域、陆路可达性（决定陆图/海图、海厂/登陆是否浪费）、寻路 20px 格、卡住自动重寻路、资源点吸附 >60px 指错、炮塔保护半径 300px、防空塔压敌机来路、固定偏移盲建会卡住等 `[CC]/[CT]`。
4. **时间与帧不对齐**：`tick=bx` 每模拟步 +1、与倍速无关；`timeMs` 每步加 `stepRate*16.666` 截断；tick 速率 ≈ `60*bt/stepRate`（`stepRate=2` 时 1x≈30 tick/s）；快照 `tick=T` 是执行 T 帧动作之前的状态，命令结果最早体现在 `T+1`；4x 每帧 2 tick、16x 每帧 8 tick 产生快照空洞（假漂移）；1x 有 138 项 checksum 失败而 2x/4x 逐帧匹配（1x 跑偏，2x–4x 保真）；`--max-ticks 108000` 实为 60 分钟（30fps）`[CC]/[实测]`。

### 3.2 机制 → 意识的补充关系

- **DNN（机制主责）**：从真实可用对局数据（replay/observe 带玩家动作流）学出上述四类机制的条件化先验——单位可用性/性价比先验、克制关系打分、地图特性条件化（map-aware）、tick/时序节奏先验；输出候选动作/单位/点位打分；后续补充**局势评估（威胁、战损交换、胜率/价值）**，用 ground truth 信号补 LLM 的意识短板。
- **Rules（只保留确定性事实与兜底）**：合法性 mask（`can_build/can_produce/min_tech`）、动作边界与可达性降级映射、`tick/timeMs/stepRate` 换算与时间对齐、fog 当前 tick 有效性、actor 调度与优先级、`99_fallback` 降级；不承担“怎么打”的主要知识来源。
- **LLM（规划/博弈/语言层）**：不要求背单位表/克制表/时间换算；消费 DNN 机制先验/局势信号与 Rules 约束，完成运营（局部/战术）、多线、博弈与长期规划。

## 4. 三层架构契约（当前代码口径）

### 4.1 Rule Layer

- 技术谱系：FSM、BT、HFSM、Utility AI、GOAP、Rule-Based System、HTN、MCTS。**FSM 只是有限状态机模型，不能代称所有规则方法**；上述为规则/搜索方法谱系。
- 当前实际落地：**Rule-Based System / Utility 规则路由**——`strategy.py` 的 `rule_router` / `route_candidates` 读取各技能 `route.md` 的 `trigger` / `score_rules` / `reason` 表达式，在 observe atoms 上求值打分并排序，带滞回（保持当前 Skill 最多 `SKILL_HOLD_CYCLES=3` 周期，+5 分）；配合 `opening_plan.py`、`HOPELESS_RATIO` 等先验。
- 职责：技能候选生成与打分、合法性/作用域校验、降级映射、机制→意识补充、actor 调度与 fallback。
- 状态字段（`current_skill`、`step_no`、冷却/黑名单等）有状态机特征，但整体不是 FSM；BT/GOAP/HTN/MCTS 未在在线运行时实现。

### 4.2 DNN Layer

**在线策略先验 MLP（已落地子集）**
- `policy_prior_weights/mlp_probe_sdk_v2.pt`：输入 609 维（302 base + 302 lag-1 delta + 1 has_prev + 4 time），3 层全连接 `609→256→128→13`（ReLU + Dropout 0.1），190,733 参数，13 类动作 softmax；SHA 记录于 `SHA256SUMS`。
- 运行时按技能允许的动作类型对概率质量求和，为 `rule_router` 技能候选打分；`off`（默认）/`shadow`/`drive`（实验）模式；CPU 推理，受控局 p95 2.4ms；离线 test macro-F1 0.3921（10 类 0.4173）。
- 特征仅来自 SDK `observe` 官方字段；训练/数据管线：pairs_v2（3.7G，1,631 局）→ obs-sdk-v1 对齐导出 → obs_sdk_v2_temporal.npz → 本地 GPU 训练 → 上传权重。

**行为克隆决策网络 DNNPolicy（DNN v1 M1）**
- 四路编码器：实体编码器（type embedding 16 + side embedding 8 + 20 维连续状态 → `Linear(44→128)+LN+GELU` → 2 层 4 头 pre-LN 自注意力 Transformer，带相对坐标偏置与 padding mask → masked mean ⊕ masked attention 池化 256 维）；地图编码器（8 通道 32×32 地图 + 8 通道有效掩码 → 3 层 3×3 卷积 16→16 stride2→32→32，GroupNorm+GELU → 全局平均池化 → `Linear(32→128)`）；全局编码器（48 维全局 + 48 维有效掩码 → 96→64→64）；历史编码器（8 帧历史摘要 128 维 + 3 维 age 特征 → `Linear(131→128)` → 1 层 GRU(128)，仅对有效帧按旧→新步进，无效帧 carry hidden）。
- 融合层：四路拼接 576 维 → `Linear(576→320)+LN+GELU+Dropout(0.1)` 得 `h_t`（320 维态势向量）。
- 多任务输出头：动作类型 8 类、actor 指针（实体 token + `h_t` → 64 → 1）、target 指针（128 实体 + none = 129）、坐标 grid 1024 + xy 2（sigmoid）、type_param（词表 1062）；弱意图头 goal(12)、region(1024)、commitment(3)、focus(6)、ttl(4)、branch_switch(1)。
- 训练：多任务交叉熵（按 `param_mask` 门控）+ 弱意图监督，AMP，按 replay 分组切分，warmup 3 + joint 8 epoch，保存最佳与最终 checkpoint。
- 时序建模说明：当前 DNN v1 历史编码器实际为 **GRU**；**LSTM** 属架构书 DNN Layer 技术谱系与早期对比基线（纯 LSTM/Transformer 历史编码两次塌缩到 macro-F1 0.087，未采用）。
- 缺口：缺 value/胜率/威胁评估头；后期可进行 RL。

### 4.3 LLM Layer

- 调用 DeepSeek API tool-calling；经济/军事双线程双决策模块（daemon A/B）错峰交替调用，决策周期约 1–2s（标称 1.25s）；`ROLE_SPLIT=1` 时 A 负责 15/10/20/30/40，B 负责 50/60/70/80/90，共享账本与回执。
- **SKILL 不是打分系统**：SKILL 是技能库/决策协议包——11 个技能（10 开局经济、15 陆图胜方开局、20 扩张、30 科技升级、40 生产、50 侦察、60 防御、70 进攻、80 后勤维修、90 应急、99 显式降级），每个含七段式 `SKILL.md`（触发条件、注入指令、数据切片、常用工具建议、完成退出条件、失败反馈、模式参数）、`READ:` 子文档与 `route.md`；另有 `profiles/duel.md`、`profiles/melee.md` 与 `_shared/`（observe_fields、action_boundary、mechanics_table.json）。打分由 `rule_router` 完成（及可选 MLP prior）。
- 决策闭环：`rule_router` 路由候选 → LLM 单次调用先 `select_skill(skill_id, step_intent)`，再输出技能作用域内动作（`LLM_MAX_ACTIONS_PER_CYCLE=4`）→ `validate_skill_scope` 做归属与作用域校验 → `translate` 转 IntentEnvelope 提交 → 执行回执与效果写入技能账本（最近回执、冷却、`no_effect` 黑名单、`current_skill`/`step_no`）→ 下一周期消费。
- **代码现状纠偏**：`validate_skill_scope` 当前是**软作用域 + 审计**（docstring：候选分数与 preferred_tools 只引导模型，不是客户端动作门禁；支持的调用全部放行；选非候选 Skill、工具超 scope、漏发 `select_skill` 记审计事件并推断归属；只有结构性不支持的 `FORBIDDEN_TOOLS` 被拒）。旧架构文档 §7.3 的“越界拒绝”已与代码漂移；只有 MLP `drive` 模式下 `_drive_filter_tool_calls` 会强制锁定 Skill 并丢弃超 scope 动作。
- `99_fallback`：零候选时显式最小动作集降级，不静默自由发挥。
- 上下文：默认 `CTX_MODE=history`，system 为 `build_static_prefix()`（SKILL_SYSTEM_PROMPT + 角色手册 + 全部 Skill 文档，前缀缓存命中约 84%），user 为 `build_dynamic_context()`（`awareness.py` 只读面板 + 路由候选索引 + 全部战场切片）+ 最近回执；`awareness.py` 只汇总 observe/账本事实，不提交动作、不校验/改写决策、不含策略门。
- 局限：推理慢、输出不稳定；对外交付不依赖 LLM 硬记铁锈机制。

### 4.4 回放采集器

- 基于 Rusted Warfare 1.15 headless 引擎与 agent SDK：加载 `.replay` 逐帧回放，通过 HTTP/NDJSON 调用 `observe` 采集单位/建筑/迷雾快照，解析 replay 指令流得到玩家动作，按逻辑 tick 对齐快照与动作。
- 逐帧校验 checksum 保真、剔除异常局；将观测编码为实体（128×20）、地图（8×32×32）、全局（48 维）、历史（8 帧）特征，生成动作类型、参数与弱意图标签；按 replay 分组切分并导出 JSONL/NPZ 数据集。
- 采集端支持多机多实例调度、断点续采与自愈，汇总各机 checksum 统计。
- 教训：8,884 局旧采集被判 `SNAPSHOT_DATA_UNUSABLE`（无玩家动作流 + 约 62% 校验失败）；机制层 DNN 训练必须使用带玩家动作流的可用数据。

## 5. 过渡策略与替换判据

- 过渡期：`skills/*/route.md` 阈值、`opening_plan.py`、`mechanics_table.json` 继续作为冷启动先验与兜底；Rules 的确定性事实（合法性、时间帧换算、可达性、调度、降级）长期保留。
- 目标态：规则层中“怎么打”的机制/打法先验逐步由 DNN 学到的机制先验接管；替换判据建议以离线/受控局指标优于规则基线为准（如 DNN 机制先验在离线 macro-F1、受控局 OP 指标上超过规则基线，且无安全墙/非法动作回归）。
- 所有新能力默认以 `off/shadow` 接入，经证据（L3/L4）后再 `drive`，保持可回退。

## 6. 待核验项与风险

- `[IN]` P1 原始 capture 快照 `tick=15, timeMs=240` → 约 62.5 tick/s；旧 519 局为 30fps（`stepRate=2` → 30 tick/s）。若 P2 来自 30fps 来源，则 `INTENT_WINDOW_TICKS=3600` 在 P1 是 60s、在 P2 是 120s；需按来源核验 tick 速率并做时间对齐（不直接改门槛）。
- `[冲突]` 机制数据存在文档冲突：战列舰价格 600 vs 1500、火炮 1700→1400、两栖飞机 1800→2000、坐标归一化 2199 vs 2179、fog 更新频率、猛犸来源描述冲突等；冲突项不得直接进训练标签。
- 当前状态（截至 2026-12-21）：三层运行时链路已接通并完成多次受控 L4 单局验证（300s 安全墙内，UNSCORED）；真局取胜尚未达成；MLP 仅 `shadow`/`drive`，无 L3/L4 证据证明改善真局；DNN v1 训练/数据管线推进中。
- 文档-代码漂移：旧架构文档对 `validate_skill_scope` 的“越界拒绝”描述已过时，以本文 §4.3 为准。

## 7. 变更记录

- 2026-12-21：新增本文件；确立六维能力阶梯（机制/操作/运营/多线/博弈/意识）与三层侧重分工；明确“机制交给 DNN 是为了补充 LLM 意识不足”；补充 DNN v1 网络结构、LLM SKILL 实际口径、回放采集器说明及待核验项。
