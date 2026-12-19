# 70_combat_attack — 军事进攻
version: 1.1.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖
（1.1.0 变更依据：B11-M0‴⁵ 败因归因 L3——新增步骤 5 兵力与 builder 纪律；
  L3 证据：run9 f=42000 战斗单位峰值含 builder×2 → f=45000 builder 全灭 → f=48000 全灭）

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
步骤 5（**硬规则**，1.1.0，L3 败因归因）**兵力与 builder 纪律**：
  - **builder 永不参战**：builder 不得作为 attack_unit / attack_move / guard / patrol 的
    subjects，也不得被派到敌 400px 内。builder 是建造与补兵的共同前提。
    理由（L3）：run9 逐帧归因——f=42000 我方战斗单位峰值 9（其中含 builder×2，说明 builder
    被带到前线），f=45000 builder 全灭 → f=47700 commandCenter 丢失 → f=48000 全灭。
  - **我方战斗单位存量 <3 且无塔**时，不要主动进攻消耗：改 set_attack_mode(defensive)
    守在己方建筑/矿机旁，并把补兵需求交回 40_production（步骤 3a）——
    「打光了就没了」：我方 combat 归零后无法再产兵防守，只能被推平。
  - 打光后**必须**在下一周期让位 40_production 补兵，而不是继续在战场上空转。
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
