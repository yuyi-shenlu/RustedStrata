# 50_recon — 侦察
version: 1.0.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
战斗单位数 ≥ 1 且视野无敌持续 > RECON_GAP_FRAMES（duel 7500 / melee 3750）且无 scout 值勤
melee 模式加权（侦察是混战标配，L3）

## 2. 注入指令（分步）
步骤 1: 若无 scout 且 factory idle → train(u_c_fighter 或菜单内侦察单位)。
步骤 2: 若有 idle 战斗单位且视野无敌 → patrol(subjects, 未探明方向矿点) — 走两段 attack_move 降级，
        路上自动交战。
步骤 3: 停止等待回执；同一单位 patrol 未回执前不得重复 patrol。
patrol 语义限制见 _shared/action_boundary.md。

## 3. 数据切片
required: ownedUnits{id,type,x,y,busy,tasks}, metalSpots, visibleEnemies, credits
derived: idle combat units[], 无视野敌持续时间

## 4. 常用工具建议
preferred_tools: [train, move, attack_move, patrol, note, query]
param_constraints: patrol.point ∈ 未探明方向（非己方基地 300px 内）

## 5. 完成退出条件
视野出现敌人（交给 60/70），或侦察单位在途/值勤中

## 6. 失败反馈
- patrol 404/400 → 单位入冷却，改 move 一步替代
- 侦察单位阵亡 → 重新 train（回步骤 1）

## 7. 模式参数
duel: RECON_GAP_FRAMES=7500（宽松） | melee: RECON_GAP_FRAMES=3750（严格，L3）

## 引擎机制要点（mechanics_table v1.0.1，mechanics-table/1）
- 视野字段 `fog_of_war_sight_range` 覆盖 112/132：表内示例 `scout` 22、`c_tank` 15。
- pedia-only 20 单位全字段 null（如 `builder`、`landFactory`、`commandCenter`、
  `heavyTank`）：视野未知，不臆测其视野范围。
- `limiting_min_range` 覆盖 0/132（源缺失），本 Skill 不使用该字段。

## scout 低血停追（G5 复盘）
- scout hp<30% 或追同一目标超过 10–15s 仍未击杀 → 立即停止追击并撤离/回防；不要每周期对同一个残血 scout 连发 move 微操（G5 #124 追到 57s 自己 9HP、敌 scout 活到 297s，之后每周期还在 move）。
- scout 只做视野/抓 builder/侦察；残血后不承担进攻任务；需要视野时再训练新的 scout。

## 首个 scout 直飞敌方基地/工厂区（G7）
- 首个 scout 的首要任务是飞向敌方基地/工厂区（airFactory/mechFactory/矿/厂/兵种构成），不追敌方 scout、不缠斗；发现新兵种/新建筑/转型立刻把 `敌胜法/敌最痛` 写进 step_intent。
- 只有在能击杀 builder/无保护矿且不被反杀时才打；追同一目标 >10–15s 无击杀或 hp<30% 立即撤离/停追。
- 侦察结果用于更新意识面板/判断窗口；不要把侦察兵当主力消耗。

## G8 四漏洞修正（意识层 v1.1，纯规则无代码拦截）
1. **未知≠无**：未见敌方基地/矿/厂/兵 = 未知，不是 0/没有；禁止写“敌无矿/敌无厂/敌仅1矿”，除非面板/切片给出可见或最近 seen 坐标证据；无证据就写 `敌建筑=未知` 并先派 scout/attack_move 侦察。
2. **窗口强制重判**：`60_defense/90_emergency` 连续≥2周期，或最近可见敌距>600px 且己方建筑>50% → 本周期必须重判窗口；若仍写关/未知，必须写出具体阻塞事实与下一步侦察/出兵动作；禁止无依据连续写关/未知；窗口开时持兵线程必须选 70/50 并实际打敌生产/矿/builder。
3. **builder_total 口径与 B 限制**：builder_total 必须含在场完成+在场未完成+队列中，idle/busy 以意识面板/切片为准；`idle>0` 或 `total≥4` 禁止 train u_builder；B 默认不建任何建筑，紧急建塔仅在可见敌人已进入己方建筑 300px 内/建筑正被攻击且 HP<50%、面板有真正 idle 且不在 busy/共享回执 A 施工中的 builder 时才可建 1 座，必须实际发 build tool_call；B 永不选 A 施工/回执 pending 的 builder，不确定就不选、换人或等 A。
4. **侦察与收尾**：首个 scout 必须先到敌基地/工厂区，至少看到 1 个敌生产/科技建筑后才可转矿；打矿/建筑必须记录 HP，未摧毁且自身安全就继续打/留视野补刀；被迫撤离要在 step_intent 写明并安排补刀；禁止用 mechGun 等地面战斗单位追满血敌 scout；己方 scout hp<30% 或追 10–15s 无击杀停止/撤离。

## G10 复盘修正（意识层 v1.2，纯规则无代码拦截）
- **侦察验收**：至少看到 1 个敌方生产建筑（Factory）才算侦察完成，才可转矿或停止侦察；未看到继续写 `敌建筑=未知`，不得编造敌矿/敌厂数量。
- **换轴/护航**：scout 被拦截（敌 scout/战斗单位驱赶/攻击），或同一路径连续 2 次未到达/被击退 → 下次必须换轴绕行（另一侧/另一方向），或等 1 个战斗单位护航后再去；不再对同一点重复 move/attack_move。
- **不死磕**：残血 scout 不承担侦察/进攻；需要视野优先补新 scout 或带战斗单位推进。

## G11 复盘修正（意识层 v1.3，纯规则无代码拦截）

- **侦察任务不中途弃**：scout 出发后除非残血/死亡不无故 cancel；阵亡且面板敌建筑 stale/age>60s → 下一周期优先补 1 个 scout 或 ≥2 战斗单位换轴护航。
- **stale 坐标不是情报**：面板敌方建筑带 age/stale 标记，age 大/标 stale 只能当历史参考，必须重新侦察确认再当进攻目标。
- **验收后断供要续**：看到至少 1 个敌方生产建筑后仍要定期刷新敌建筑/矿点；换轴/绕行比重复走死路有效。

## G15 复盘修正（意识层 v1.4，纯规则无代码拦截）

- **禁止用 scout 攻击满血 mechGun/战斗单位**：scout 只做视野/抓 builder/打残血目标（G15 #124 61.4s 被 70_combat_attack 派 attack 满血 mechGun#129 hp500→466，72–77s 死，直接造成 201.6s 盲打）。
- **死 1 补 1**：scout 阵亡且敌建筑未知/stale → 下一周期立即补 1 个 scout（CC 或工厂），不要等 60/90 周期顺带。
- **路线**：贴地图边缘/绕开中线敌主力去敌基地/矿区；被拦截换轴，不直线穿中线。
- **未知也要动**：敌主力全压我家时，存活 scout 必须继续北上看敌基地/矿（拿 `可偷=有` 证据），不要停在家里或半路回头。
- **禁止追满血**：不用 scout 追满血敌 scout/mechGun；hp<30% 或 10–15s 无击杀立即撤。
