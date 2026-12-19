# 90_emergency — 应急（P0 最高优先级）
version: 1.0.0 | owner: skill-library | mode_params: profiles/*.md 可覆盖

## 信息时效规则（每次决策必读）
所有 subjects、builder/factory/actor、target_id 和 actionId 都必须取自本轮最新战况摘要与菜单；
不得复用前一轮或历史对局中的单位 ID、目标 ID、菜单 actionId。若目标本轮已消失，基于当前战况
选择仍有效的替代目标；没有有效目标时等待下一轮。发出命令后读取下一轮的当前任务/队列/单位状态，
确认是否产生效果，再决定继续、改目标或重试；HTTP 已接收不等于游戏内效果已确认。

## 1. 触发条件
己方建筑 hp < 50%×maxHp 且敌距该建筑 < 400
抢占一切低优先级 Skill 的 actor（生产照常，进攻转回防）
（EMERGENCY_HP_RATIO=0.5 / 敌距 400 证据等级: L3 回放取证 + W7 病例标定，可调参数）

## 2. 注入指令（分步）
步骤 1: 确认受袭建筑与敌距离/类型。
步骤 2: 附近 idle 战斗单位 → attack_move 压向威胁（一步/周期）或 set_attack_mode(defensive) 驻守。
步骤 3: credits 允许且 builder 可用 → build 炮塔于受袭建筑旁（借 20/60 的选址规则）。
步骤 4: 停止等待回执。
READ: 60_defense/turret_siting.md（炮塔选址共用）

## 3. 数据切片
required: ownedUnits{id,type,x,y,hp,maxHp,busy,tasks}, visibleEnemies{id,type,x,y,hp}, credits
derived: 受袭建筑列表（hp<0.5max）、敌距表、idle combat/builders

## 4. 常用工具建议
preferred_tools: [build, train, move, attack_move, stop, guard, note, query]
param_constraints: 同 60/70 约束（attack 目标只在切片 enemies 内选）

## 5. 完成退出条件
受袭建筑 hp 回升（builder 修复生效）或敌离开 400px → 降回常规路由

## 6. 失败反馈
- 指令 404 → 目标/单位失效，重读切片
- 连续 3 周期威胁未减 → 保持本 Skill 但 audit 记 emergency_stuck（供验收审查）

## 7. 模式参数
duel/melee: 阈值同默认（无模式分化证据）
