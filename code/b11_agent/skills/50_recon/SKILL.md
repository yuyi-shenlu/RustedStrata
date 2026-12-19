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
