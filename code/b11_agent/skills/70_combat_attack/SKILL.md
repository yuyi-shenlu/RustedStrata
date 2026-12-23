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

## 2.5 偷矿意识（每周期必查，纯文本无拦截；独立偷矿 skill = `75_raid`，可偷=有 且窗口开时优先选 75_raid，本 skill 专注正面接战/推进）
- 每周期先看面板/切片：敌矿、敌 builder 的坐标/HP/age/附近守军 → 在 `[意识]` 写 `可偷=有/无/未知(依据:...)`；无可见/最近 seen 证据 = `可偷=未知`（先派 scout 侦察），不是“无”。
- `可偷=有` 且窗口=开：本周期必须实际发 `attack_move/attack` 去打敌矿/敌 builder（1–2 个机动单位绕侧即可，不派主力 all-in、不添油）；不要等敌矿“绝对安全”才动。
- 目标优先级：敌 builder > 敌矿/T2-T3矿 > 敌产兵厂 > CC > 敌战斗单位；禁止所有攻击只打战斗单位（G14：35/35 全打战斗单位、0 次打矿/builder）。
- 打前写退出条件：敌 scout/mechGun 回防 / hp<30% / 目标连续 2 次 200 仍无 HP 下降 → 撤或换目标；执行后下一周期核对目标 HP/是否消失，未摧毁且安全就补刀。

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

## 批量命令与进攻五问（G3 复盘，意图规则）
- 一次 attack/attack_move 的 subjects 建议 ≤3–4 个本轮可见且确认存活的 ID；遇 404 不要重发原整组，下一轮先 observe 再拆存活小队发（G3 一次 9 单位 attack_move 因 1 个死 ID 整组 404，8 个活单位移动丢失）。
- 主力 all-in 前先答五问：① 能打赢当前守军？② 目标 builder/矿/工厂/CC？③ 撤退路线？④ 家里经济/塔够撑？⑤ 敌方支援多久到？答不清则做 1–3 台小股偷袭/拆矿，不把全部主力压上；G3 264s P0 16 mechGun vs P1 11+1 但 P1 有 5 厂/科技/经济 10k，直接 all-in 风险很高，更应早期 144–230s 抓 builder/拆矿。
- 目标优先级：builder/矿 → 工厂 → CC → 战斗单位；不要追单个残血单位追半张图。

## 胜负路径与生产端目标（G7）
- 每周期在 step_intent 写四字段 `[意识] 敌胜法/敌最痛/我打法/窗口`；目标坐标/数量引用意识面板与切片，不凭记忆。
- 窗口=开必须真实发起 `attack_move/attack`，目标优先级：`敌 builder > T2/T3矿/矿机 > T2厂/产兵厂 > airFactory/landFactory/mechFactory > CC > 敌战斗单位`；禁止所有攻击只打战斗单位。
- 敌单维/脆皮（如仅空军无地面）且我方有克制手段时，优先拆其生产建筑与矿，逼其断产能；不要只在家杀敌单位。
- 若敌防空/兵力明显优势，则改小股骚扰 builder/矿，不 all-in；等待窗口/科技/经济转化。

## G8 四漏洞修正（意识层 v1.1，纯规则无代码拦截）
1. **未知≠无**：未见敌方基地/矿/厂/兵 = 未知，不是 0/没有；禁止写“敌无矿/敌无厂/敌仅1矿”，除非面板/切片给出可见或最近 seen 坐标证据；无证据就写 `敌建筑=未知` 并先派 scout/attack_move 侦察。
2. **窗口强制重判**：`60_defense/90_emergency` 连续≥2周期，或最近可见敌距>600px 且己方建筑>50% → 本周期必须重判窗口；若仍写关/未知，必须写出具体阻塞事实与下一步侦察/出兵动作；禁止无依据连续写关/未知；窗口开时持兵线程必须选 70/50 并实际打敌生产/矿/builder。
3. **builder_total 口径与 B 限制**：builder_total 必须含在场完成+在场未完成+队列中，idle/busy 以意识面板/切片为准；`idle>0` 或 `total≥4` 禁止 train u_builder；B 默认不建任何建筑，紧急建塔仅在可见敌人已进入己方建筑 300px 内/建筑正被攻击且 HP<50%、面板有真正 idle 且不在 busy/共享回执 A 施工中的 builder 时才可建 1 座，必须实际发 build tool_call；B 永不选 A 施工/回执 pending 的 builder，不确定就不选、换人或等 A。
4. **侦察与收尾**：首个 scout 必须先到敌基地/工厂区，至少看到 1 个敌生产/科技建筑后才可转矿；打矿/建筑必须记录 HP，未摧毁且自身安全就继续打/留视野补刀；被迫撤离要在 step_intent 写明并安排补刀；禁止用 mechGun 等地面战斗单位追满血敌 scout；己方 scout hp<30% 或追 10–15s 无击杀停止/撤离。

## G10 复盘修正（意识层 v1.2，纯规则无代码拦截）
- **敌主力压家时**：不要所有攻击全打战斗单位；可见敌人里优先打落单 builder/矿/落单建筑（或绕后打其矿/厂逼回防），只把战斗单位当路障。
- **单机 1vN 退出条件**：以少打多必须写清退出条件（hp<30% / 敌增援到达 / 目标超时未摧毁）并实际撤离；不添油、不对满血集群反复 attack。
- **T2 单位**：我方 T2 厂完工后，配合 T2 主力 `u_mechMinigun` 推进；`mechMissile` 只对空。

## G11 复盘修正（意识层 v1.3，纯规则无代码拦截）

- **stale 坐标不当目标**：进攻前读敌方建筑 age/stale；age>60s 或标 stale 的旧坐标先侦察/换轴，不拿旧位置当追击依据。
- **击杀核实**：同一目标连续 2 次 200 受理仍无 HP 下降/消失 → 换目标或集中 ≥2 单位，不单机添油；200=受理不是击杀。
- **攻击分配**：每轮先看可见 builder/矿/落单建筑，不要把几乎所有 attack 都打在战斗单位上；至少按可见收益选择目标。
- **退出条件执行**：写明退出条件即执行，不原地反复 attack 满血集群。
