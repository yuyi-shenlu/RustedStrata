# 70_combat_attack — 军事进攻
version: 1.0.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
视野内敌距己方 idle 战斗单位 < ENGAGE_RANGE(duel 700 / melee 500) 且该单位 busy=0
duel 模式首攻时点提前：进度 < FIRST_ATTACK_DEADLINE(8%) 未首攻 → 路由器对 70 加权提醒

## 2. 注入指令（分步）
步骤 1: 从数据切片选目标: 只从当前 enemies 列表选 id（目标时效硬规则，禁止攻击记忆中的 id）。
步骤 2: 距离门槛: 敌距该战斗单位 ≥ ENGAGE_RANGE 时不得发 attack/attack_move —— 改为
        attack_move 压向敌方向一步或等待。
步骤 3: attack_unit(subjects=[idle 战斗单位], target_id=选定敌 id)。
步骤 4: 停止等待回执；unit_unavailable(404) → 目标已亡/不可用，重读切片换目标。
READ: engage_rules.md
READ: target_selection.md

## 3. 数据切片
required: ownedUnits{id,type,x,y,hp,maxHp,busy,tasks}, visibleEnemies{id,type,x,y,hp}
derived: idle combat units[]、敌距表（敌×己战斗单位距离矩阵，≤8×8 截断）

## 4. 常用工具建议
preferred_tools: [attack_unit, attack_move, move, stop, set_attack_mode, note, query]
param_constraints: attack_unit.target_id ∈ 当前 visibleEnemies；subjects ∉ 建筑/builder

## 5. 完成退出条件
目标阵亡/消失 → 重选或退出；敌离开 ENGAGE_RANGE → 退出（交回 50/60）

## 6. 失败反馈
- attack 404 unit_unavailable → 目标 id 从切片消失即失效；账本记 cooldown（目标 30s），
  本周期改选切片内其他真实存在的目标 — 禁止重试同一 id（三硬伤·目标时效修复）
- 200 受理但 EFFECT_WINDOW_FRAMES 内目标 HP 无下降且我方无位移 → 记 no_effect，让位重算
- hp<0.15×max → 立即移交 60_defense retreat

## 7. 模式参数
duel: ENGAGE_RANGE=700, FIRST_ATTACK_DEADLINE_PROGRESS=0.08 | melee: 500 / 0.15（L3）

## 引擎机制要点（mechanics_table v1.0.1，mechanics-table/1）
- 固定射击 `is_fixed_firing == true` 单位（`c_artillery`、`combatEngineer`、`lightSub`
  及 13 个 bug 派系单位）交战时避免频繁改位（固定射击语义来自表）。
- `is_fixed_firing` 仅 22/132 有值（true 16 / false 6，如 `c_helicopter`、`plasmaTank`、
  `scout`），其余 110 为 null → 按上方旧规则处理，不臆造。
- 射程字段 `max_attack_range` 覆盖 106/132（表内示例 `c_tank` 130、`c_artillery` 290、
  `c_mammothTank` 190）；仅作机制参考，不替代 ENGAGE_RANGE 门槛。
- `armour`、`limiting_min_range` 覆盖 0/132（源缺失），不得臆造数值。
