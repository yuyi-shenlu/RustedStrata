# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001-DECISION-MIGRATION v1.1.0 §2 M-01/§3-2/§3-3
# （人类批准 2026-12-11：①等值迁移+②REV-D1+③REV-D2 全批；本文件为等值迁移档）
# 文法：受限布尔表达式（atom 名/数值/比较符/AND/OR/NOT/括号）；无算术/无调用/无赋值。
# atom 语义与阈值取值见 strategy.py 路由引擎数据供给（阈值一律读 profiles/defaults.md 链）。
skill_id: 90_emergency
always_available: false
trigger: emergency_building_present
score: 100
reason: 建筑#{emergency_building_head} hp={emergency_building_hp_ratio}<0.5 且敌距<400
