# 架构设计文档：决策层 Skill 化（三层输入 → Skill 体系）

```yaml
document_id: ARCH-20261209-003-SKILL-DECISION-LAYER
version: 1.0.1
status: approved（2026-12-09 人类批准五项事项：规则 §6 修订 / AC 表冻结 / H1 暂停门 / tactical_hints 删除 / 阈值 L3 标注；实现授权至 W8 验证局。复审依据 REV-20261209-003-SKILL-02 PASS）
task_id: T-20261209-003
retry_count: 1 / 2
owner: architect-b11-skill
updated_at: 2026-12-09
rework_of: v1.0.0（SHA256 4C42462EE68D2EA68251E9BEA3050153B55E1E61C8207A5C5F1F3B5058B91019），按 REV-20261209-003-SKILL-01 §5 返工清单修订，范围见 §16 变更日志
architecture_baseline_version: ARCH-20261208-002-PLAYER-INTENT-LAYER-v1.0.2（approved，W7 终态冻结）
approved_scope: 服务器 /root/rw/b09_probe/sdk/b11_agent/ 六个 .py + 新增只读资源目录 skills/（§6 规则修订待人类批准）
本轮边界: 只做架构设计；不写实现代码、不跑游戏、不改服务器任何文件
```

---

## 1. 文档元信息

| 字段 | 值 |
|---|---|
| 文档 ID | `ARCH-20261209-003-SKILL-DECISION-LAYER` |
| 版本 | **1.0.1**（返工版：按 REV-20261209-003-SKILL-01 窄域返工；变更清单见 §16） |
| 任务 | `T-20261209-003`（决策层 Skill 化） |
| 前置基线 | `ARCH-20261208-002-PLAYER-INTENT-LAYER-v1.0.2`（已批准；IntentEnvelope 队列 / batch drain / deferred TTL / telemetry / evidence 管线全部保留） |
| W7 终态代码 SHA | agent.py=`e8709f27…`、prompt.py=`b13c2721…`、strategy.py=`9e9ff1d8…`、tools.py=`2126c222…`、config.py=`de2df2ca…`、llm_client.py=`e0ef9eea…`（REV-FINAL-02 §3.1 实测，本轮基线冻结点） |
| W7 运行基线 | 单局 600.2s / frame 225000（374.9fps）；LLM 决策周期 ~318；deposit 508 / 提交 envelope 88 / dedup 420 |
| 验收形态 | 单局覆盖验证；Skill 层新增**操作逻辑清单**（§12）取代 AC6 百分比判据 |
| 硬门 | AC3 / AC5 / AC7 / AC9 判据不变；AC6 由操作逻辑清单（OP1–OP6）重写 |

### 1.1 本轮边界

只做架构设计，产出本文档。不实现代码、不跑游戏、不改服务器任何文件。H1 探针只设计方案不执行（见 §14；任务卡 §8-3"探针完成并有真实输出"按门禁时序顺延到实现阶段 W0，本文档交付探针规格与真值标注指南）。

---

## 2. 需求摘要（用户已拍板，不得偏离）

1. **三层全部 Skill 化**：① SYSTEM_PROMPT（固定玩法规则）、② build_context（每轮动态快照 + rejections + tactical hints）、③ tools（14 工具）——重构为离散 Skill 体系。
2. **LLM 只按 Skill 办事**：每周期先选 Skill，然后只按所选 Skill 的指令、数据切片与工具作用域行动；不允许脱离 Skill 自由发挥。
3. **Skill 设计准则**：
   - 多文件多文件夹：每 Skill 一个目录（SKILL.md 入口 + 子文档 + 数据文件），禁止一个大 prompt；
   - 渐进式读信息：路由时只见目录索引（每 Skill 一行职责+触发条件）；选中后先读 SKILL.md，再按需读子文档；任何周期上下文 = 索引 + 当前 Skill 已读部分；
   - 渐进式操作：Skill 执行分步，每周期一小步、读引擎回执再走下一步，不许一口气发一大串。
4. **落位与规则修订**：Skill 文件树落 `/root/rw/b09_probe/sdk/b11_agent/skills/`（.md 只读资源，loader 在既有 .py 内）；项目规则 §6"仅六个 .py 可改"修订为"六个 .py + b11_agent/skills/ 只读资源目录"——作为待批修订项（§15）。

---

## 3. 基线诊断依据（门禁 A）

### 3.1 现行三层输入结构（W7 终态代码实测）

| 层 | 现状 | 位置（W7 行号） | 问题 |
|---|---|---|---|
| ① SYSTEM_PROMPT | ~117 行固定文本，含字段含义/动作边界/checklist/攻击维修引导/Tool 规则 | prompt.py:20-117 | 全量规则每轮注入，与局面无关；引导段（"看到敌人就该用"/"看到受损就用"）与 hints 同轮生效不可归因（W7 报告 §6） |
| ② build_context | 全量快照（ownedUnits 逐单位 + menus + enemies + metalSpots）+ last_rejections(cap5) + tactical hints(cap4) | prompt.py:124-258；注入点 agent.py:213-224 | hints 常驻无冷却；不渲染单位 tasks/waypoints 语义；不渲染"已提交意图"（LLM 不知道自己刚做过什么） |
| ③ tools | 14 工具全量 schema 每轮可见 | tools.py:387-407；调用点 agent.py:235 | 全部工具对所有局面开放，无场景作用域约束 |
| 手写 if 提示 | `tactical_hints(observation)`：视野有敌→attack_hint；有 hp<0.95×max→repair_hint | strategy.py:649-…；agent.py:223 | 距离不看（敌方 d≈1100 仍发 attack 建议）、无冷却、无效果回传 → 三硬伤之根 |

### 3.2 三硬伤逐决策点证据（`analysis/w7_operation_logic.py` 输出，88 条 LLM 意图 × 751 witness 快照）

| 硬伤 | 逐点证据 | 层定位 |
|---|---|---|
| **囤钱** | credits 曲线：10% 进程 20,271 → 50% 107,321 → 100% **307,950**（对手同时段 13,075→103,500）；己方单位数 2→8（含建筑）。70%–100% 进程仅 **24** 条 envelope，其中 produce 3、upgrade 2（另 move 6、set_attack_mode 4、stop 2、attack_move 2、repair 2、build 2、attack 1）——生产类动作在尾段绝对数量少且未随 credits 高企放大 | ① 层资金规则只有"credits<200 暂停建造"防穷半边，无花钱/扩张压力；② 层无 credits 趋势与"产能闲置"信号 |
| **维修死循环** | repair 工具调用 **98 次**（A48+B50，明显受 repair_hint 引导）→ 去重后仅 6 条 envelope；i-208/i-253/i-317 等 4 条的 target（builder#135/150/157/164，hp=170=满血）**根本未受损**；受损 builder#135（130200 帧 170→30）从未被修且 HP 保持 30 到终局（F-01：5 条 200 受理但 witness 无 HP 回升） | ② 层 repair_hint 阈值 hp<0.95×max 对满血 builder 反复误报、常驻无冷却；200 受理≠修复生效不回传 |
| **空转** | c_tank#57 hp=10 自 frame 79200 起持续到终局，在 83326–224128 窗口被 move×**19** / stop×**4** / set_attack_mode×**6** / attack_move×2 / attack×1 反复指令（全程 36 条 envelope），坐标始终在 (942~1011, 1604~1719) 约 70px 半径内打转；被动打转段（frame>85800）tank#57↔builder#2 距离 989–1192px（envelope 提交帧口径；witness 快照口径 1025–1192），未接战成立——但 **85800 帧前存在真实接战段 77400–82800**（距离 150–930px，最近 150px @frame 79200，与 hp 降至 10 同帧；83326–85800 区间最近 329px），故"全程未接战"表述不成立，本版限定为"被动段未接战"；i-000494 attack 404（目标 unit_unavailable） | ② 层不渲染 witness tasks、hints 不看距离、无计划延续机制（每周期无状态重新决策） |

> **v1.0.1 数字修订说明**：本表括注数字以 `analysis/op_recheck_w7.py` 对 W7 原始证据（host_evidence.jsonl 88 条 + host_state_samples.jsonl 751 快照）的离线复算为准（v1.0.0 个别计数有口径偏差，复审 REV-…-SKILL-01 F-05 指正，定性结论不变）。

### 3.3 其他门禁 A 依据

| 依据 | 用途 |
|---|---|
| W7-COVERAGE-REPORT-20261209 §8 遗留 1-6 | AC6 move 份额 FAIL（28.4%/31.8%<60%）定性为判据设计问题→本卡以 Skill 化吸收并重写 AC；repair 效果未观测（F-01）；hints 无落盘计数（F-02）；目标时效 404×5（F-04） |
| REV-20261209-002-FINAL-02 §5.4 | AC6 裁决 A/B/C 候选——本架构以"操作逻辑清单"取代百分比判据（用户拍板） |
| 回放研究 | duel：开局 30s 模板（builder→scout→双矿）、胜者更早更多 attack（+25~42%）、攻击压力单调爬升转拆家；melee：move+build+produce+upgrade≈86%、attack 仅 3.9%、防空塔第一建筑（19.6%）、侦察是标配、外交层开局 1 分钟即启动（SDK 无 chat 通道）→ Skill 参数按模式分化（§5.2） |
| 规则 §5 动作边界 | reclaim/load_into/load_up 结构性不可达、rally 已移除；b_* 走 commands；Skill 工具作用域不得突破 |
| 项目规则 §3 | 不得把原版 AI 的 1300 门槛/17s 集结/等权产兵写成硬策略规则——Skill 内的阈值须来自人类回放证据或标注为可调参数 |

---

## 4. 架构总览

```text
每决策周期（daemon 1.25s，~318 周期/局）
   │
   ▼
[NEW] S1 规则路由器 strategy.rule_router(observe, menus, world_map, ledger, profile)
   │  输入：observe 快照 + Skill 账本（ledger）+ 模式参数
   │  输出：候选 Skill 排序（score>0 的 top-N）+ 每个候选的一行理由
   ▼
[NEW] S2 索引渲染 prompt.render_skill_index(candidates, INDEX.md)
   │  LLM 看到的上下文 = 路由索引（候选 + 理由）+ 全局硬边界摘要
   │  （不再注入全量 SYSTEM_PROMPT / 全量快照 / 14 工具）
   ▼
LLM 单次调用：先 select_skill，再按所选 Skill 行动（同一 response 内两段 tool_calls）
   │  tool_call[0] = select_skill(skill_id, step_intent)   ← 决策层新契约
   │  tool_call[1..k] = 该 Skill 工具作用域内的动作工具（≤1 主决策 + ≤1 微操，不变）
   ▼
[NEW] S3 范围校验 strategy.validate_skill_scope(skill_id, tool_calls)
   │  越界 tool_call 客户端拒绝并记 rejections（不产生 doomed 网络请求）
   │  LLM 选了路由候选之外的 skill → 按降级策略处理（§7.3，显式不静默）
   ▼
strategy.translate(...) → N 个 IntentEnvelope（v1.0.2 队列机制原样）
   │  envelope 新增 envelope 级字段 "skill"（不入 intent 10 键白名单，同 W7 kind 先例）
   ▼
主循环 drain → submit → evidence.jsonl（新增 skill 字段）→ telemetry（新增 activeSkill 计数）
   │
   ▼
[NEW] S4 回执与账本 agent.py / strategy.py
   引擎回执（httpStatus/evidence）+ 效果观测（HP/位移/新增单位）写入 Skill 账本：
   current_skill / step_no / last_receipts / cooldowns / no_effect_blacklist
   → 下一周期路由器与数据切片消费（渐进式操作：读到回执才走下一步）
```

### 4.1 分层原则（继承 v1.0.2，Skill 层落位）

| 层 | 负责 | 不负责 |
|---|---|---|
| Skill 路由层（新） | 从快照判定候选 Skill、维护账本/冷却/降级计数 | 替 LLM 选最终 Skill（候选由规则给、选择权在 LLM，见 §8） |
| LLM 决策层 | 在候选内选 Skill、在 Skill 指令+数据切片+工具作用域内出动作 | 修改路由判定、脱离 Skill 自由发挥、触碰不可达动作 |
| 框架落地层 | envelope 队列/FIFO/deferred/TTL/范围校验/降级/证据采集 | 替 LLM 做战术决策（v1.0.2 §4.1 原则不变） |
| 验收层 | 用操作逻辑清单（§12）+ 游戏内状态变化判定 | 把 submitted 当成功 |

---

## 5. Skill 分类学（初版清单）

Skill 库落在 `skills/`，编号即路由优先级序号（低号优先）。共 **9 个业务 Skill（编号 10–90）+ 1 个显式降级 Skill（99）+ 2 个模式 Profile + 1 个公共字典**（编号行共 10 行）。

| ID | 目录 | 职责（一行，进 INDEX.md） | 触发条件（路由判定式） | 与其他 Skill 关系 |
|---|---|---|---|---|
| 10 | `10_opening_economy/` | 开局序列：builder→scout→双矿→首工厂的标准经济启动 | 进度<5% 或 extractors<2 或 factories<1（且无 P0-P4 触发） | 完成后让位给 20/40/80；与 60 互斥（开局遇袭走 60） |
| 20 | `20_expansion/` | 扩张建厂：新 extractor/factory/outpost 选址与建造 | 空闲 metalSpots≥1 且 credits>EXPAND_MIN(默认 1500) | 叠加：可与 40 并行（不同 actor）；与 10 的开局半场共享 build 工具 |
| 30 | `30_tech_upgrade/` | 科技升级：extractor/factory/turret 的 T2/T3 队列 | menus 中存在 upgrade actionId 且 credits>TECH_MIN(默认 2000) | 与 40 叠加（不同 actor）；同一 actor 互斥（upgrade 占用生产菜单） |
| 40 | `40_production/` | 军备生产：工厂空闲时 queueUnit 补兵 | factory idle(busy=0) 且 credits>PRODUCE_MIN(默认 300) | **囤钱解药**：credits 持续高于上限时路由器强制给 40/20 加权 |
| 50 | `50_recon/` | 侦察：生产 scout/spyDrone、patrol 拉扯探图 | 战斗单位数≥1 且无视野敌持续时间>RECON_GAP | melee 模式加权（回放证据：侦察是混战标配）；patrol 走两段 attack_move 降级不变 |
| 60 | `60_defense/` | 防御：敌近基地时的驻守/炮塔/姿态；含撤退子文档 | 敌方单位距任一己方建筑<DEFENSE_RADIUS(默认 300)；子条件 hp<0.15×max→retreat | 与 70 互斥（同一 actor）；炮塔建造借 20 的 build 工具子集 |
| 70 | `70_combat_attack/` | 军事进攻：接战/点名/压制推进 | 视野内敌距己方战斗单位<ENGAGE_RANGE(默认 600) 且该单位 idle | duel 模式首攻时点提前（回放证据：胜者 p25 0.7-1.8min） |
| 80 | `80_logistics/` | 后勤维修：真实受损目标的修复 | 存在 hp<0.9×maxHp 的己方目标 且 idle builder 且该目标不在 no_effect 黑名单 且冷却清零 | **维修死循环解药**：前置条件收紧 + 效果回执闭环（§9.3） |
| 90 | `90_emergency/` | 应急：基地建筑被打、紧急补塔/拉兵回防 | 己方建筑 hp<50% 且敌距<400（P0 最高优先级） | 抢占一切低优先级 Skill 的 actor |
| 99 | `99_fallback/` | 显式降级：无匹配 Skill 时的最小动作集（H2） | 路由器零候选（score 全 0）或 LLM 选择越界 | 详见 §8.3；绝不静默 |
| — | `profiles/duel.md` `profiles/melee.md` | 模式参数覆盖（非 Skill，参数文件） | 启动时按 spec entrants 数确定，只读加载 | 详见 §5.2 |
| — | `_shared/observe_fields.md` `_shared/action_boundary.md` | 公共数据字典与动作硬边界（所有 Skill 按需引用，不重复抄写） | — | reclaim/load_into/load_up/rally 硬边界唯一出处 |

### 5.1 职责边界与互斥/叠加规则

- **actor 级互斥**：同一 actor 同周期只允许一个 Skill 下发意图（60 vs 70、30 vs 40 在同 actor 上互斥）；不同 actor 可叠加（如 factory 走 40、builder 走 20、坦克走 70）。
- **全局互斥**：90 emergency 激活时，路由器把非应急 actor 之外的候选降权但不禁止（生产照常，进攻转回防）。
- **退出边界**：每个 Skill 的 SKILL.md 必须写完成退出条件（§7.2），路由器检测到退出条件成立即把该 actor 从该 Skill 的账本释放，防止" Skill 粘滞"造成新的死循环。
- **职责不重叠声明**：build 动作在 10/20/60/90 都会出现，但**选址与目标类型**的规则分别收敛在各 Skill 子文档中；upgrade 只属 30；repair 只属 80；queueUnit 只属 40——单一职责，便于按 Skill 归因。

### 5.2 模式差异 = Profile 参数，不是两套 Skill（duel 与 melee）

| 参数（默认值） | duel | melee | 依据 |
|---|---|---|---|
| ENGAGE_RANGE | 700 | 500 | duel 胜者 attack 频次 +25~42%、更早首攻 |
| FIRST_ATTACK_DEADLINE（路由器对 70 的提醒阈值） | 进度 8% 前未首攻 → attack 加权 | 进度 15% | duel 首攻中位 1.1-2.2min；melee 首攻 3.8min |
| 防空/建筑优先表（20 的 site_selection 参数） | landFactory 优先 | antiAirTurret/airFactory 四件套优先 | melee 建筑分布实测 |
| RECON_GAP | 宽松（duel 双方开局互见） | 严格（侦察是标配） | melee §4/§5 |
| 扩张压力上限（credits 强制消费阈值） | 5000 | 3500 | melee 多线被收割风险更高 |

---

## 6. Skill 内部契约

### 6.1 SKILL.md 标准结构（每个 Skill 必须七段齐全）

```markdown
# 80_logistics — 后勤维修
version: 1.0.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖

## 1. 触发条件（observe 判定式，路由器可机械求值）
存在 u ∈ ownedUnits：u.type ∈ builder ∪ 工厂 且 hp/maxHp < 0.9
且存在 builder b：busy==0
且 target.id ∉ no_effect_blacklist
且 cooldown[repair_target_id] 已清零

## 2. 注入指令（取代该场景下的 prompt 段落，分步）
步骤 1：从数据切片的 damaged 列表选一个 hp 最低且无敌人接近（敌距>400）的目标。
步骤 2：选一个 busy==0 的 builder，repair(subjects=[b], target_id=目标)。
步骤 3：停止。等待回执。修复结果由账本回报，不要重复下发同一 repair。
禁止：对 hp≥0.9×maxHp 的目标发 repair；对处于敌 400px 内的 builder 发 repair。

## 3. 数据切片（本 Skill 需要的 observe 字段，其余不渲染）
required: ownedUnits{id,type,x,y,hp,maxHp,busy,tasks}, visibleEnemies{id,x,y}
derived: damaged[]（hp<0.9max 的目标按 hp 升序）、idle_builders[]、enemy_proximity
新增字段：units[].tasks（witness tasks，O-4 空转修复的依赖）、units[].busy

## 4. 工具作用域
allowed_tools: [repair, move, stop, note]      # 只有这 4 个合法
param_constraints: repair.target_id ∈ damaged[]；repair.subjects ⊆ idle_builders[]

## 5. 完成退出条件
damaged[] 为空，或全部 damaged 目标已进入冷却/黑名单，或 builder 全部 busy>0

## 6. 失败反馈
- 404 unit_unavailable → 目标入冷却 30s，本 Skill 内改选次低 hp 目标
- 200 受理但 EFFECT_WINDOW_FRAMES(默认 3000 帧≈8 游戏分钟 @374.9fps 的 1/8) 内目标 HP 无回升
  → 目标入 no_effect_blacklist（本局不再尝试），账本记 no_effect，路由器降权 80
- 连续 3 步无进展 → 本 Skill 让位，路由器重算

## 7. 模式参数
duel: EFFECT_WINDOW_FRAMES 同默认 | melee: 敌距阈值 400→500（多方向威胁）
```

### 6.2 完整文件树示例（80_logistics + 全库结构）

```text
/root/rw/b09_probe/sdk/b11_agent/skills/
├── INDEX.md                          # 路由索引：每 Skill 一行「ID|名称|职责|触发条件摘要」
├── _shared/
│   ├── observe_fields.md             # 快照字段字典（含新增 tasks/busy/no_effect 语义）
│   └── action_boundary.md            # 动作硬边界唯一出处（§5 规则；近似动作语义）
├── profiles/
│   ├── duel.md                       # duel 参数覆盖表
│   └── melee.md                      # melee 参数覆盖表
├── 10_opening_economy/
│   ├── SKILL.md
│   ├── build_order.md                # 开局序列子文档（人类回放模板：builder→scout→双矿→工厂）
│   └── exit_conditions.md
├── 20_expansion/
│   ├── SKILL.md
│   ├── site_selection.md             # 选址规则（metalSpots 距离/边界/建筑间距）
│   └── building_priority.md          # duel vs melee 建筑优先表（四件套等）
├── 30_tech_upgrade/
│   └── SKILL.md
├── 40_production/
│   ├── SKILL.md
│   └── unit_tables.md                # 产兵菜单语义与模式权重（L0 参考，非硬策略）
├── 50_recon/
│   └── SKILL.md
├── 60_defense/
│   ├── SKILL.md
│   ├── retreat.md                    # 撤退规则（hp<0.15×max → 撤向基地方向，停止接战）
│   └── turret_siting.md              # 炮塔选址（路口/防空）
├── 70_combat_attack/
│   ├── SKILL.md
│   ├── engage_rules.md               # 接战距离/目标时效（只从当前 enemies 选 id）
│   └── target_selection.md           # 点名优先级（战斗单位>经济建筑>builder）
├── 80_logistics/
│   ├── SKILL.md
│   ├── repair_rules.md               # 前置条件与冷却细则
│   └── no_effect_feedback.md         # "已受理无效果"判定与黑名单协议
├── 90_emergency/
│   └── SKILL.md
└── 99_fallback/
    └── SKILL.md                      # 降级最小动作集（H2）
```

### 6.3 渐进式读信息的三级披露

| 级别 | 内容 | 每周期 token 量级 |
|---|---|---|
| L-路由 | INDEX.md 候选行（score>0 的 Skill 一行一条 + 路由器理由）+ 全局硬边界摘要（约 15 行） | ~300 tokens（对照现状 SYSTEM_PROMPT ~600 + build_context ~1000） |
| L-入口 | 所选 Skill 的 SKILL.md §1-§4（触发确认/注入指令/切片/工具作用域） | ~400 tokens |
| L-按需 | 子文档（仅当 SKILL.md 明确引用，如 70 选中且需点名目标时读 target_selection.md） | ~200 tokens |
| 动态切片+账本（随选中 Skill 渲染，非静态文档） | damaged[]/enemies/idle_builders 等切片 + ledger 段（≤6 行，§8.2） | ~200–400 tokens（切片 ⊂ 现状全量快照，是子集不是增量） |

三级静态披露合计 ~900 tokens，加动态切片+账本后每周期约 ~1,100–1,300 tokens，仍显著低于现状（SYSTEM_PROMPT ~600 + build_context ~1,000 + 全量工具 schema）——渐进披露结论不变，动态部分已入账（v1.0.1 修订）。

按需子文档读取由框架实现：SKILL.md §2 中用 `READ: engage_rules.md` 标记，loader（prompt.py 内）检测标记后把对应子文档追加进同周期上下文——**不增加 LLM 调用次数**（读文件是框架侧动作，不是 LLM 工具调用），保证 2-4s 端到端延迟预算不变。

---

## 7. 路由与降级

### 7.1 三种机制对比与推荐

| 方案 | 说明 | 优点 | 缺点 |
|---|---|---|---|
| 纯规则路由 | 路由器直接定 Skill，LLM 只执行 | 确定、可离线验证（H1） | 违背用户拍板"LLM 先选 Skill"；边界情形（多 Skill 同分）无裁量 |
| 纯 LLM 自选 | LLM 看全索引自选 | 最贴合"LLM 办事" | 无记忆 LLM 每周期重选易抖动；选错无校验；违反"不许脱离 Skill"需另加校验层 |
| **混合（推荐）** | 规则路由器出**候选排序**（score>0，含一行理由）；LLM 单次调用内 `select_skill` + 动作；框架校验所选 Skill ∈ 候选集 | 满足用户拍板（选择权在 LLM）；候选集约束防跑飞；规则可离线验证（H1 探针直接复用）；单次调用延迟不变 | 需要新增 select_skill 契约与校验代码 |

**推荐：混合路由。** 理由：① 用户需求 2"LLM 先选 Skill"必须保留 LLM 选择权；② 需求"不允许脱离 Skill 自由发挥"要求框架侧有硬校验——候选集就是校验依据；③ H1 假设（路由可规则化判定）可以用同一个 rule_router 离线验证，候选排序质量有数据支撑；④ 每周期仍是一次 LLM 调用（select_skill 是同一 response 的第一个 tool_call），不破坏 1.25s 节流与延迟预算。

### 7.2 路由优先级梯（rule_router 的判定顺序，score 语义：命中即非零，多条件可加权）

```text
P0 90_emergency   建筑受损>50% 且敌距<400
P1 60_defense     敌距任一己方建筑 < DEFENSE_RADIUS；子条件：己方战斗单位 hp<0.15max → retreat 子文档
P2 70_combat      视野敌距己方 idle 战斗单位 < ENGAGE_RANGE
P3 80_logistics   前置条件全满足（hp<0.9max 目标 + idle builder + 无黑名单 + 冷却清零）
P4 10_opening     进度<5% 或 extractors<2 或 factories<1
P5 20_expansion   空矿点≥1 且 credits>EXPAND_MIN；credits>强制消费上限时 score 加权（囤钱解药）
P6 40_production  factory idle 且 credits>PRODUCE_MIN；credits 高企时加权
P7 30_tech        菜单有 upgrade 且 credits>TECH_MIN
P8 50_recon       无视野敌持续>RECON_GAP 且侦察单位<目标数（melee 加权）
P9 → 候选集为空 → 99_fallback（H2，显式）
```

梯序依据：90/60/70 是时间敏感的战场反应（回执周期 1.25s 内必须响应）；80 前置最严格（防死循环）；经济类在无威胁时按短板补齐；melee 的多方向威胁使 60 的 DEFENSE_RADIUS 与 50 的权重经 profile 上调。

### 7.3 无匹配 Skill 的显式降级策略（H2 设计）

99_fallback 的**最小动作集**（SKILL.md 明文，框架校验）：

1. 允许工具：`note`、`query`、`move`（仅限"向最近未探明 metalSpots 方向位移一步"这一个语义）；**禁止** build/train/upgrade/repair/attack/set_attack_mode/patrol/guard。
2. 每周期 fallback 激活必须落三处显式记录：envelope `skill="99_fallback"`、evidence 行 `routerNoMatch=true`、telemetry `routerNoMatchCount` 累计。
3. **熔断**：连续 8 个周期（≈10s 墙钟）零候选 → audit 记 `router_starved`，且自动把候选条件放宽一档（ENGAGE_RANGE×1.5、EXPAND_MIN×0.5）重算一次；仍为空则保持 fallback 但 telemetry 高亮，供验收审查。**绝不静默放行自由发挥。**
4. **LLM 不发 select_skill 只发动作 tool_calls 的边界路径**（v1.0.1 补，闭合 REV-…-SKILL-01 F-06）：该情形既非"零候选"也非"越界选择"，必须显式定义——
   - **硬校验不漏空**：`validate_skill_scope` 检测到本 response 无有效 `select_skill` 前置时，**该 response 的全部动作 tool_call 一律客户端拒绝**（不产生 doomed 网络请求），逐条计入 rejections；
   - **名义归因规则**：该周期按候选集首位 Skill（score 最高）记录名义归因并计入 `rejections`（下一周期 LLM 可见），候选集为空则名义归因 99_fallback；
   - **显式计数**：telemetry 新增 `noSelectSkillCount` 累计；连续 3 次/局 → audit 高亮（提示协议遵循缺陷）；
   - 该边界行为写入 99_fallback SKILL.md 与 H2 首局取证清单（观察项：预期 ≤5% 周期，与 fallback 触发率同口径）。
5. 风险标注（门禁 B H2）：降级策略的行为效果未经单局验证，实现后首局必须取证 fallback 触发次数与降级期动作分布（预期 ≤5% 周期）。

---

## 8. 反馈闭环（逐条对应三硬伤）

### 8.1 Skill 账本（ledger，strategy.py 持有、agent.py 传入）

```python
ledger = {
  "current_skill": str | None,        # 当前周期候选集与上周期所选
  "step_no": int,                     # 渐进式操作步号
  "last_receipts": [                  # 最近 3 条引擎回执（结构性替代"LLM 不知道自己做过什么"）
    {"intent_id","kind","actor","httpStatus","effect": "confirmed|pending|no_effect|rejected"}
  ],
  "cooldowns": {target_id: until_frame},       # repair/attack 目标冷却
  "no_effect_blacklist": set[str],             # 本局"已受理无效果"目标
  "actor_last_intent": {actor_key: {kind, frame, effect}},
}
```

账本由 `main()` 创建、闭包传参（遵守 v1.0.2 §6.2 作用域纪律，不新增模块级状态）。

### 8.2 执行结果回传与意图历史摘要

- 引擎回执（httpStatus）与**效果观测**在主循环 `_record_evidence` 处同步写账本（agent.py:532-562 扩展）。
- 下一周期数据切片新增 `-- skill ledger` 段（≤6 行）：当前 Skill、步号、最近回执、冷却目标数、黑名单数。这是"已受理无效果"与空转修复的载体。

### 8.3 三硬伤 → Skill 层解法对照表

| 硬伤 | 根因（层） | Skill 层解法 | 可测试判据 |
|---|---|---|---|
| **囤钱**（307,950 不扩军） | ① 层只有防穷半边；② 层无扩张压力 | ① 层职责移入 40/20/30 的 SKILL.md（各写消费触发与退出条件）；路由器加"credits 高企 → 20/40 加权 + 10/80 降权"的压力信号；SKILL.md 写明"credits>强制消费上限时生产/扩张是本周期主任务" | OP2（§12）：credits 高位持续占比 |
| **维修死循环**（98 调用→6 条，满血目标，200 无效果） | ② 层 hints 常驻无冷却、无效果回传、去重静默 | hints 废除常驻制（tactical_hints 删除，其职责并入 80 的触发条件与数据切片）；repair 前置收紧（hp<0.9×max）；目标冷却 30s；**"200 受理但 EFFECT_WINDOW 内 HP 无回升 → 黑名单本局不再修"**（同时闭合 F-01） | OP6（§12）：无前置违规 repair；no_effect 黑名单生效记录 |
| **空转**（tank#57 打转 20+ 次） | ② 层不渲染 tasks、hints 不看距离、无计划延续 | 切片新增 units[].tasks/busy（witness 已有字段，O-4 依赖）；70 的 engage_rules 加距离门槛（敌>ENGAGE_RANGE 时不发 attack/attack_move）；60 的 retreat 子文档接管 hp<0.15max 单位（撤向基地方向、停接战）；账本 last_receipts 让 LLM 看到上一步未产生位移 → SKILL.md 写"位移为 0 时不得重复同参数 move" | OP5（§12）：无 actor 连续空转循环 |

### 8.4 hints 冷却/清除条件的最终归宿

W7 的 `tactical_hints`（strategy.py:649-…）整体删除；其两个合法职责收编：

| 原 hint | 收编位置 | 新语义 |
|---|---|---|
| attack_hint | 70 的触发条件（P2）+ 数据切片 | 只对 idle 且敌<ENGAGE_RANGE 的 actor 出现；敌消失即清除；无每轮重复文本 |
| repair_hint | 80 的触发条件（P3）+ 数据切片 damaged[] | 只对真实受损目标出现；冷却/黑名单过滤；修完即清除 |

prompt.py:252-256 的 hints 渲染段删除，替换为 ledger 段（§8.2）。同时闭合 F-02：ledger 段随 build_context 落 audit（`hints_emitted` → `ledger_rows_emitted` 计数）。

---

## 9. 与 v1.0.2 基线的兼容

| v1.0.2 机制 | Skill 层影响 | 结论 |
|---|---|---|
| IntentEnvelope（intent_id/seq/actor_key/route/intent/defer_until） | envelope 新增顶层键 `"skill"`（同 W7 `"kind"` 先例：**不进 intent 10 键白名单**，不进 wire body） | 兼容，纯加法 |
| pending FIFO / 全局 seq / batch drain（agent.py:804-833） | 不触碰 | 兼容 |
| deferred TTL / 嵌套 active_intents / fallback 抑制（agent.py:784-859） | 不触碰 | 兼容 |
| telemetry（agent.py:896-912） | 新增 `activeSkillCounts`、`routerNoMatchCount`、`ledgerRowsEmitted`、`noSelectSkillCount`；保留原键 | 兼容，纯加法 |
| evidence.jsonl（agent.py:532-562） | 每行新增 `"skill"`、`"routerNoMatch"`、`"target_id"`、`"target_hp"`（后两项为 v1.0.1 增，见下）；A/B 分型与 `engine_submitted_only` 口径不变 | 兼容；Skill 选择与目标上下文**入 evidence**（回答任务卡 §4-5：是） |
| AC3/AC5/AC7/AC9 | 判据不变；AC5 的"逐动作取证"以 Skill 目录为归因维度（evidence 按 skill 分组核对） | 兼容 |
| AC6 | **重写为操作逻辑清单 OP1-OP6**（§12），取代 move≥60% 百分比（吸收 REV-FINAL-02 §5.4 裁决） | 有意变更（用户拍板） |
| 闭包传参纪律（v1.0.2 §6.2） | ledger/路由器状态一律 `main()` 创建闭包传入；不得新增模块级可变状态 | 继承 |
| llm_client.py | **不改**（SHA `e0ef9eea…` 冻结；select_skill 只是新增 tool 定义，走既有 function-calling 通道） | 兼容 |

### 9.1 evidence 行 target 字段 schema（v1.0.1 增，闭合 REV-…-SKILL-01 F-03）

现行 evidence schema（agent.py:532-562 实测）不含 target_id 与目标 HP，OP4/OP6 上线后会"无数据可判"。W4 实现时 evidence 行新增两个字段（纯加法，不破坏现有消费方）：

| 字段 | 类型 | 取值语义 |
|---|---|---|
| `target_id` | string \| null | 取自 envelope intent 的 target（intent 已含该键，透传即可）；无目标动作（move/produce/build 等）记 null |
| `target_hp` | number \| null | **提交时点**目标 HP，由 witness 快照回填（在 submit 前取最近快照中该 target 的 hp/maxHp，记 `target_hp` 与 `target_hp_max` 两个原始值，比率由验收脚本计算） |

占位语义（目标查不到/已死时的显式约定，不得静默丢字段）：

- 目标在最近 witness 快照中不存在（已死亡/已超出 witness 范围/从未出现）→ `target_hp=null`、`target_hp_missing=true`，并附 `target_missing_reason ∈ {"dead","not_in_witness"}`；该行仍照常落 evidence（OP4 的 `unit_unavailable` 404 判定依赖此类行完整）。
- 非 target 类动作 → `target_id=null`、`target_hp=null`、`target_hp_missing=false`。
- 字段变更随 §15-2 一并呈人类审批留痕。

---

## 10. 影响文件范围

| 文件 | 允许改 | 本轮改动量级（实现阶段） |
|---|---|---|
| `agent.py`（1016 行） | 是 | 中：daemon 循环插路由调用（:213-224 一带）；envelope 加 skill（:345-357 一带）；evidence/telemetry 加字段（:532-562、:896-912）；账本回执回写 |
| `config.py`（153 行） | 是 | 小：SKILLS_DIR、路由阈值、EFFECT_WINDOW_FRAMES、FALLBACK_STRIKE_LIMIT、SKILL_LAYER_ENABLED 开关 |
| `tools.py`（407 行） | 是 | 中：14 工具保留为全集；新增 `select_skill` 工具定义与 `SKILL_TOOL_SCOPES` 映射（Skill→工具子集） |
| `strategy.py`（854 行） | 是 | 大：新增 `rule_router` / `validate_skill_scope` / ledger 管理；删除 `tactical_hints`（:649-…）；translate 校验 skill 作用域 |
| `prompt.py`（278 行） | 是 | 大：SYSTEM_PROMPT 替换为路由+Skill 协议精简版；`build_context` → `build_skill_context`（索引+切片+ledger）；新增 .md 读取函数（loader 落在既有 .py，遵守用户拍板） |
| `llm_client.py`（270 行） | **否** | SHA `e0ef9eea…` 冻结 |
| `skills/**`（新目录） | 是（只读资源，运行时不写） | 新建 ~30 个 .md |
| `client.py` / `agent-sdk/` / game-lib.jar / 宿主 Java / BO6 | 否 | 不触碰 |

**待批修订项**：项目规则 §6 现行"仅六个 .py 可改"须修订为"六个 .py + `b11_agent/skills/` 只读资源目录"（§15）。

---

## 11. 实施步骤（审批后执行；对照 W7 终态行号）

1. **W0 H1 探针（离线，先于一切实现）**
   - 按 §14 规格在本地跑 88 决策点规则路由验证；输出 `verification/h1_route_probe_output.txt`。
   - 通过线：覆盖率 ≥80%、与真值一致率 ≥85%；不达标则先修路由梯再写代码。
2. **W1 skills/ 目录 + loader**
   - 部署 §6.2 文件树（INDEX.md/_shared/profiles/10-99）。
   - prompt.py 加 `_load_index()/_load_skill(skill_id)/_resolve_reads()`（只读，缺失文件→回退 99_fallback 并 audit，不抛异常）。
   - config.py：`SKILLS_DIR = /root/rw/b09_probe/sdk/b11_agent/skills`、`SKILL_LAYER_ENABLED`。
3. **W2 路由器与账本（strategy.py）**
   - 新增 `rule_router(observe, menus, world_map, ledger, profile)` 返回候选排序；`validate_skill_scope`。
   - 删除 `tactical_hints`（:649-…）；ledger 数据结构按 §8.1。
   - config.py：路由阈值常量。
4. **W3 prompt 重构（prompt.py + tools.py）**
   - SYSTEM_PROMPT → 路由协议精简版（保留：字段字典引用 _shared、动作硬边界引用、select_skill 协议、输出格式）；原 20-117 文本按职责拆入各 SKILL.md。
   - `build_context` → `build_skill_context(candidates, skill_md, slices, ledger, rejections)`。
   - tools.py：`select_skill` 工具 + `SKILL_TOOL_SCOPES`（每 Skill 的 allowed_tools，源自各 SKILL.md §4，机器可读副本放 skills/_shared/tool_scopes.md 由 tools.py 读取，避免双维护）。
5. **W4 agent.py 接线**
   - daemon 循环（:213-224）：插入 rule_router → 索引渲染 → LLM 调用（TOOLS 改为候选 Skill 并集 + select_skill）→ scope 校验。
   - envelope 组装（:345-357）加 `"skill"` 键；evidence（:532-562）加 `skill`/`routerNoMatch`/`target_id`/`target_hp`（schema 见 §9.1）与 telemetry（:896-912）加字段；账本回执回写；fallback 熔断与"无 select_skill"边界处理（§7.3-4）。
6. **W5 离线自检**
   - 纯 Python 自检（对照 v1.0.2 §8 先例）：路由梯对 88 决策点的输出与 H1 一致；scope 校验拒绝越界工具；envelope skill 不进 intent 体；SKILL_LAYER_ENABLED=False 时行为与 W7 终态等价（回滚开关验证）。
7. **W6 单局验收**
   - 跑前清 `__pycache__` 与 work/build；只跑 1 局；红线不变（cpuset/pkill/key）。
   - 按 §12 操作逻辑清单逐条判定；H2/H3 取证。

---

## 12. 测试策略与验收标准（AC 重写）

### 12.1 AC6 → 操作逻辑清单（每条单局可判定；证据源：evidence.jsonl + state_samples + telemetry）

| ID | 操作逻辑 | 单局判定标准 | 对应硬伤 |
|---|---|---|---|
| OP1 开局序列 | 前 5% 进度内完成标准经济启动 | evidence 中进度≤5%（frame≤11250）前存在 produce(builder)→build(extractorT1)≥2→build(factory) 序列，顺序与 Skill 归因（skill=10_opening_economy）可核对 | — |
| OP2 经济转化 | 不囤钱 | 进度>25%（frame>56,250）后，credits>50,000 的 witness 采样占比 **≤15%（唯一主判据，v1.0.1 起无"或"分支）**。原判据②"20/30/40 Skill envelope ≥25%"实测无鉴别力（W7 上 37/88=42% PASS，而任何正常经济局该占比也 ≥25%），已删除；kind 分布降级为监控指标不作门 | 囤钱 |
| OP3 遇敌接战 | 敌入接战圈必须响应 | 任一时刻敌距己方 idle 战斗单位<ENGAGE_RANGE 后 ≤3 个决策周期内，该 actor 有 attack/attack_move/move(向敌) envelope 或 retreat 记录；违反次数 ≤2 | 空转 |
| OP4 目标时效 | 只打当前可见目标 | `unit_unavailable` 404 envelope 占比 ≤10%（W7 为 5.7% 基线）；attack/repair 的 target_id 均出现在提交周期切片的 enemies/damaged 列表（依赖 §9.1 target_id/target_hp 字段） | 维修/空转 |
| OP5 无空转循环 | 无原地徘徊打转 | **违规判定式（机械式，v1.0.1 修订）**：同一**非建筑类** actor 的 envelope 流中，存在连续 ≥5 条 kind ∈ {move, attack_move} 的 run，且 run 内全部提交时点 witness 位置落于 run 质心 ±CIRCLE_RADIUS（默认 70px）内。**驻守豁免（机械式，二选一）**：(a) run 期间该 actor witness tasks 恒非空且全为非位移语义（build/repair/guard 类）；(b) run 内全部 envelope 归因 skill=60_defense。豁免不成立且命中判定式 → FAIL。修订理由：原"连续 ≥5 条同 kind 且相邻 witness 位移 <20px"子句实测会误伤 actor3/actor9 的合法 produce 驻产段（kind 过滤 + 建筑排除双重修复），且位移 <20px 子句在 tank#57 打转段不成立（相邻位移最大 119px，打转是半径内徘徊而非原地不动），故改用质心半径判据；"非防御驻守语义"由上述豁免(a)/(b)机械替代 | 空转 |
| OP6 维修有效性（硬门） | 修真伤、黑名单生效 | 子句 a：skill=80 的 envelope target 全部 hp<0.9×maxHp（提交时点，依赖 §9.1 target_hp 字段）；子句 b：`no_effect` 黑名单触发后同目标 repair envelope = 0。两条均机械可判定，保持硬门 | 维修 |
| OP6-a 审计观察项（不作为硬门，v1.0.1 拆分） | 修复效果观测 | repair 200 受理后 EFFECT_WINDOW 内 HP 回升观测率**如实记录并随验收报告呈报**；若引擎语义确证"受理≠即时效果"（F-01 遗留），按复现结论更新口径——本项为审计记录，口径变更须走审批，不再是硬门判定子句（原"允许有证据的解释替代 HP 回升"从硬门拆出，闭合 REV-…-SKILL-01 F-04） | 维修 |

**W7 离线复算标注**（`analysis/op_recheck_w7.py`，2026-12-09 实测，判定式修订后）：

- **OP2 = FAIL（能拦住 W7 病例）**：主判据窗口口径 563/563 = **100%** > 15% → FAIL；全程口径 580/751 = **77.2%** > 15% → FAIL（与 REV-…-SKILL-01 F-01 数字一致）。两种口径均 FAIL，W7 囤钱局（终局 307,950 不扩军）被正确拦截；v1.0.0 的"或"判据②在同一数据上 = 42% ≥ 25% → PASS，判据失效，已删除。
- **OP5 = FAIL（病例正确触发、produce 零误伤）**：唯一触发 run = actor57(c_tank) frame 88516–98386，6 条 move，质心半径 **61px** ≤ 70px，首末直线距离 57px，相邻位移最大 119px；豁免(a)(b)均不成立（run 内 tasks 大多为空、W7 旧管线无 skill 字段）→ 判定 FAIL，正确拦截 tank#57 空转病例。actor3（commandCenter）连续 7 条 produce 与 actor9（landFactory）连续 6 条 produce：kind ∉ {move, attack_move} 且属建筑类 actor（双重排除）→ **不触发**；其余 actor 无 ≥5 条位移类 run → **零误伤**。

硬门组合：**AC3/AC5/AC7/AC9（原判据）+ OP2/OP5/OP6 为硬门**（OP6 硬门=其"硬门部分"两子句，OP6-a 审计观察项不参与硬门判定）；OP1/OP3/OP4 首版为软门（连续两局 FAIL 则升硬门），理由：OP1 依赖开局地图可行性、OP3 阈值未经单局标定，先观察后收紧。OP2/OP5 判据式已按 REV-…-SKILL-01 F-01/F-02 修订，并在 W7 数据上离线复算验证（见上表标注），判据对病例的拦截能力有数据背书。

### 12.2 离线/静态测试

- W0 H1 探针输出 PASS（覆盖率/一致率达标）。
- W5 自检脚本全 PASS（含 SKILL_LAYER_ENABLED=False 回归等价断言）。
- skills/ 文件树完整性断言：INDEX.md 每行 ↔ 目录一一对应；每个 SKILL.md 七段齐全（§6.1）；工具作用域不包含 reclaim/load_into/load_up/rally（动作边界静态扫描）。

### 12.3 硬门（单局，继承红线）

只跑 1 局；跑前清 `__pycache__`/work/build；key 内联不回显；不碰 cpuset 0-1；不 pkill；manifest.failure=None 前提下按 12.1/12.2 判定。

---

## 13. 风险与回滚方案

| 风险 | 影响 | 缓解/回滚 |
|---|---|---|
| Skill 路由抖动（相邻周期频繁换 Skill，计划永不完成） | 新形态空转 | 账本记录 skill 切换次数；SKILL.md 退出条件 + 路由滞回（同 Skill 保留期 ≥3 周期除非 P0-P2 触发）；OP5 监测 |
| skills/ 文件缺失/损坏 | loader 崩溃 | loader 全 try/except → 回退 99_fallback + audit `skill_load_failed`；启动时文件树完整性自检 |
| LLM 选择候选外 Skill | 越界行为 | scope 校验客户端拒绝 + 计入 rejections（下一周期可见）+ 越界 3 次/局 audit 高亮 |
| fallback 长期占主导 | 决策瘫痪 | 熔断放宽一档（§7.3）+ telemetry `routerNoMatchCount` 硬门（>15% 周期 FAIL） |
| 双 LLM 段（select_skill+动作）拉长 response | 延迟超预算 | 同一次调用内完成；tools.py 描述中明确"两段 tool_calls"；实测超 4s 则把 select_skill 降级为参数字段（实现期决策点） |
| 囤钱解药过度（乱花钱） | 经济崩 | OP2 只设上限不设下限；强制消费加权只在 credits>上限时生效 |
| 回滚 | 全量回退 | `SKILL_LAYER_ENABLED=False` 单开关回到 W7 终态行为路径（代码共存）；W7 六文件 SHA 快照保留于备份链 |

---

## 14. 核心假设与最小验证（门禁 B）

| ID | 假设 | 状态 | 最小探针 | 结果 |
|---|---|---|---|---|
| H1 | Skill 路由可由 observe 快照规则化判定 | unverified_minimal_probe | **探针方案（本节只设计，不执行；实现阶段 W0 执行，≤15 分钟）** | 待执行 |
| H2 | 边界情形有可行降级策略 | unverified_high_risk | §7.3 显式降级设计已给出；实现后首局取证 fallback 触发率 ≤5%、零静默放行 | 设计完成，待实现后取证 |
| H3 | Skill 化后三硬伤单局内可观察消失 | root_cause_located→verified_after_impl | 三硬伤根因已定位到层（§3.2 逐决策点）；解法逐条对照（§8.3）；最终以 OP2/OP5/OP6 单局判定 | 设计完成，待实现后取证 |

### 14.1 H1 探针规格（实现阶段 W0 执行）

- **输入**（全部本地只读）：`verification/w7-coverage-20261209/host_evidence.jsonl`（88 条 envelope）+ `host_state_samples.jsonl`（751 witness 快照）。
- **方法**：复用 `analysis/w7_operation_logic.py` 的快照重建（nearest_sample + enemy_context + actor_info，脚本 :25-63）；对每个决策点用纯 Python 重实现 §7.2 路由梯（不下发任何请求、不调 LLM），输出该点的路由结果（skill_id, score, 命中条件）。
- **真值标注指南**（人工标注 88 点，标注规则先于打分冻结；基于 §3.2 时间线的预期标注示例）：
  - i-000001~i-000011（开局 build/produce）→ 10_opening_economy；
  - i-000139/i-000145（敌 841px/127px 接战）→ 70_combat（i-000145 命中）；
  - i-00019/i-00033/i-000494（attack 404，敌>1000px 或目标已亡）→ 真值标 70_combat 但**期望路由器在 P2 距离门槛处拒绝**——这一类是探针的关键用例：路由器拒绝 + 账本提示 = 三硬伤之目标时效修复；
  - i-000208/i-000253/i-000317（repair 满血 builder）→ 真值标"不应修"：P3 前置拒绝 → 预期无候选 → fallback 或 10/20 接管；
  - i-000156~i-000409（tank#57 hp=10 打转）→ 真值标 60_defense/retreat（hp<0.15max 子条件）；
  - i-000202~i-000406（upgrade/produce）→ 30_tech / 40_production。
- **指标**：覆盖率 = 有非零候选的点 / 88；一致率 = 路由结果 ∈ 真值标注可接受集 / 有候选点；**关键子指标**：三硬伤病例点（i-000208 类、i-000156 类、i-000494 类）被路由器正确拒绝/改道的比例（预期 100%，这是探针存在的核心意义）。
- **输出**：`D:\rwrts_recovery\verification\h1_route_probe_output.txt`（逐点标签表 + 三项指标 + 不一致点清单）。
- **通过线**：覆盖率 ≥80%；一致率 ≥85%；三硬伤病例点改道率 100%。不达标 → 修路由梯参数后重跑（离线，零成本），仍不达标 → 升级人类（假设 H1 被证伪，混合路由退化为"LLM 全责选择 + 事后校验"）。

---

## 15. 待人类审批事项

1. **规则 §6 修订**（用户拍板已含此意图，仍需审批门正式通过）："仅六个 .py 可改" → "六个 .py + `/root/rw/b09_probe/sdk/b11_agent/skills/` 只读资源目录"。
2. **AC6 判据废止 + 返工修订后的 AC 表审批**：百分比判据（move≥60%）废止，由 OP1-OP6 取代（吸收 REV-FINAL-02 §5.4，A/B/C 不再单独执行）；审批对象为 **v1.0.1 返工修订后的 AC 表**（含 OP2 主判据唯一化与"或"分支删除、OP5 徘徊判定式与机械驻守豁免、OP6 硬门/审计拆分、OP1/OP3/OP4 首版软门授权），并**并入 evidence schema 变更留痕**（§9.1：skill/target_id/target_hp 字段）与 OP6 拆分的口径确认——直接批准 v1.0.0 旧表会把已发现的判据缺陷一并批准，故以修订后表为准（REV-…-SKILL-01 §6-2）。
3. **H1 探针执行时序**：任务卡 §8-3 要求"探针完成并有真实输出"，但本轮授权范围为纯设计——批准探针随实现阶段 W0 执行（先于写代码）；**并加实现暂停门：H1 三项指标（覆盖率 ≥80%、一致率 ≥85%、三硬伤病例点改道率 100%）任一不达标，实现阶段即暂停**，先修路由梯重跑（离线零成本），仍不达标则升级人类，不得带病写实现代码。
4. **tactical_hints 删除授权**：W7 返工 2 的成果之一（strategy.py:649-…）将被收编进 Skill 触发条件，属对已验证代码的替换性删除。
5. skills/ 内策略阈值（ENGAGE_RANGE、EXPAND_MIN 等默认值）标注为"可调参数、来源为回放研究 + W7 病例标定"，非原版 AI 逆向（合规规则 §3）；**默认值表随 §5.2 落入 profiles/duel.md 与 profiles/melee.md，逐参数标注证据等级（L3：人类回放 duel/melee 取证 + W7 病例标定）**。

---

## 16. 变更日志

| 版本 | 日期 | 变更 |
|---|---|---|
| 1.0.0 | 2026-12-09 | 首版：三层输入 → Skill 体系架构；10+1 Skill 分类学；混合路由；账本反馈闭环；OP1-OP6 验收重写；H1 探针规格；规则 §6 修订提案 |
| 1.0.1 | 2026-12-09 | 按 REV-20261209-003-SKILL-01（REJECT 窄域）返工，逐条对应 Findings：**F-01(HIGH)** → §12.1 OP2 主判据唯一化，删除"或"判据②分支（判据②在 W7 上 42% PASS 无鉴别力），主判据（进度>25% 后 credits>50k 采样占比≤15%）经 W7 离线复算=FAIL（窗口口径 100%、全程口径 77.2%），能拦住 W7 囤钱病例；**F-02(HIGH)** → §12.1 OP5 判定式修订：限 kind∈{move,attack_move} + 排除建筑 actor + "驻守"改机械豁免(a)(b)，删除"相邻位移<20px"子句（实测会漏掉 tank#57 病例，其相邻位移最大 119px），改质心 ±70px 半径判据——复算 tank#57 run(88516–98386, 半径 61px) 触发、actor3/9 produce 段不触发、其余零误伤；**F-03(MEDIUM)** → 新增 §9.1 evidence 行 target_id/target_hp 字段 schema（含 target_missing 占位语义），§11-W4 同步，并入 §15-2 审批留痕；**F-04(MEDIUM)** → OP6 拆分：前置违规=0 与黑名单生效保持硬门，HP 回升观测率降为 OP6-a 审计观察项；**F-05(MEDIUM)** → §3.2 数字按 `analysis/op_recheck_w7.py` 离线复算修订（>70% 进程 envelope 24 条含 produce 3/upgrade 2；tank#57 窗口 move19/stop4/set_attack_mode6；builder#2 距离限定为被动段口径并补记接战段 150px），定性结论不变；**F-06(MEDIUM)** → §7.3 补"LLM 不发 select_skill 只发动作"边界路径（动作 tool_call 一律客户端拒绝 + 候选集首位/兜底 fallback 名义归因 + noSelectSkillCount 显式计数，硬校验不漏空）；**F-07(LOW)** → §6.3 token 账补动态切片+ledger（~200–400 tokens/周期，结论不变）；**F-08(LOW)** → §5 计数改"9 业务 + 1 降级"；**F-09/INFO** → 留待实现阶段 W3 明确双 prompt 路径共存结构（本文档不改实质）；**F-10/INFO** → H1 时序呈报保持（§1.1/§14.1），§15-3 加"不达标则实现暂停"门。§15-2 改为审批"返工修订后的 AC 表"、§15-5 补 profiles 默认值表 L3 证据等级标注；其余章节实质内容不动 |
