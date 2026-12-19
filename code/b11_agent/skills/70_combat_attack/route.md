# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-03/§3-2/§3-3
skill_id: 70_combat_attack
always_available: false
trigger: enemy_near_idle_combat
score: 80
reason: 敌#{engage_enemy_head}距idle战斗单位#{engage_unit_head} {engage_dist}px<ENGAGE_RANGE
