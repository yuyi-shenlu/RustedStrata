# 80_logistics — 后勤维修（维修死循环解药）
version: 1.0.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
# skills_data_revision: d3-20261216（D3 仅同步 repair 域 legacy/extended 数据开关说明，默认 legacy 行为不变）

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件（observe 判定式，路由器可机械求值）
存在 u ∈ ownedUnits：u.type ∈ builder ∪ 工厂 且 hp/maxHp < 0.9
且存在 builder b：busy == 0
（D-USER-20261211-SKILLUNBLOCK：黑名单/冷却不再过滤候选——damaged[] 全量供给；
是否回避某目标按 no_effect_feedback.md 诊断规则由指挥官决定）
可修目标域（默认 legacy）: builder ∪ 工厂（landFactory/airFactory/seaFactory）；
extended 数据开关默认不启用（见 repair_rules.md；切换须另行审批）。
匹配为大小写敏感子串：小写 turret 不匹配 c_antiAirTurret（如需覆盖须显式 Turret token）。

## 2. 注入指令（分步）
步骤 1: 从数据切片 damaged[] 选一个 hp 最低且无敌接近（敌距>400）的目标。
步骤 2: 选一个 busy==0 的 builder → repair(subjects=[b], target_id=目标)。
步骤 3: 停止。等待回执。修复结果由账本回报，不要重复下发同一 repair。
禁止: 对 hp≥0.9×maxHp 的目标发 repair；对处于敌 400px 内的 builder 发 repair。
READ: repair_rules.md
READ: no_effect_feedback.md

## 3. 数据切片
required: ownedUnits{id,type,x,y,hp,maxHp,busy,tasks}, visibleEnemies{id,x,y}
derived: damaged[]（hp<0.9max 的 builder/工厂按 hp 升序）、idle_builders[]、enemy_proximity
（tasks/busy 语义见 _shared/observe_fields.md — O-4 空转修复的依赖）

## 4. 常用工具建议
preferred_tools: [repair, move, stop, note, query]
param_constraints: repair.target_id ∈ damaged[]；repair.subjects ⊆ idle_builders[]

## 5. 完成退出条件
damaged[] 为空，或无可用 builder，或按 no_effect_feedback.md 诊断全部目标暂不处理

## 6. 失败反馈
- 404 unit_unavailable → 冷却事实登记（11250 帧事实戳），本 Skill 内改选次低 hp 目标；
  冷却期满后可重试（按 no_effect_feedback.md）
- 200 受理但 EFFECT_WINDOW_FRAMES(3000 帧) 内目标 HP 无回升 → no_effect 事实登记
  （板 [BL] 标注）；按 no_effect_feedback.md 四步诊断（建造者忙？被打断？路径不可达？
  目标已死？）再决定重试/换目标——**不做整局无脑拉黑，不路由降权**
- 连续 3 步无进展 → 本 Skill 让位，路由器重算

## 7. 模式参数
duel: EFFECT_WINDOW_FRAMES=3000 同默认 | melee: 敌距阈值 400→500（多方向威胁）

## B 不得 repair/move A 的施工 builder（G6 复盘）
- B 只对**完全空闲且共享回执无 `[daemon A]` build 受理/pending** 的 builder 发 `repair`；任何 A 正在建矿/建厂/建塔的 builder 都禁止被 B 选中 repair/move。
- G6 241.3s A 用 #513 建三厂，B 240.8/243.3s 同用 #513 repair，导致到 307s 仍无三厂；269.8–274.2s A/B 又争 #296，A build 404、#296 死亡。
- 没有符合条件的空闲 builder 就不发 repair，改让战斗单位顶住或等下一轮；优先保证 A 的施工不被打断。
