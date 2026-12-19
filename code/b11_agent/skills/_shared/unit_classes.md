# unit_classes.md — 单位类型标记表（ARCH-20261211-001 v1.1.0 §2 M-26，RC-m5）
# 数据表迁出 strategy.py:872-876（+ 出口层 _OUTLET_NON_COMBAT_TYPES/_TURRET_MARK）；
# 引擎逐行解析 KEY: value（逗号分隔标记，子串匹配语义与迁出前逐值一致）。
# 等值保证：本表值 == 迁出前 .py 常量逐值相同（C21c golden 钉死）。
# D3 新增（ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0 §4.2 b，skills_data_revision: d3-20261216）：
#   repair 目标域模式数据开关，默认 legacy（旧行为逐值不变）；extended 仅离线对比/另行审批后才切换。
#   匹配语义为大小写敏感子串（与 strategy.py damaged 判定一致）：
#   小写 turret 只匹配小写 turret（如 c_turret_t1），不匹配 c_antiAirTurret；
#   需要覆盖 c_antiAirTurret 等大写 Turret 类型时必须显式提供 Turret token（不得声称小写 turret 匹配它）。
# _NON_COMBAT_MARKS（回滚路径 tactical_hints 专用）随 M-22 byte-frozen 保留 .py，不迁（RC-m5）。
_BUILDING_MARKS: commandCenter, Factory, extractor, turret, wall, Antinuke, nuke, Fabricator, bunker, outpost
_FACTORY_TYPES: landFactory, airFactory, seaFactory
_EXTRACTOR_MARKS: extractor, refinery
_REPAIRABLE_TYPES: builder, landFactory, airFactory, seaFactory
_REPAIRABLE_TYPES_EXTENDED: builder, landFactory, airFactory, seaFactory, extractor, refinery, commandCenter, turret, Turret
_REPAIR_DOMAIN_MODE: legacy
_OUTLET_NON_COMBAT_TYPES: builder, scout
_TURRET_MARK: turret
# D4 新增（ARCH-20261217-002 v1.0.1 §4.2 b，skills_data_revision: d4-20261217）：
#   引擎机制路由数据开关，默认 off（旧行为逐值不变；active 须人类另批 D4-2）。
#   阈值/覆盖门控数据在本表，strategy.py 只读取+校验（缺失/非法 fail-visible audit
#   mech_route_data_fallback 并回退默认值）；_MECH_ROUTE_MODE: off|active；
#   _MECH_MIN_OWN_COVERAGE ∈ [0,1]（own_mech_coverage_ok 阈值）；
#   _MECH_AA_MIN_ENEMY_AIR 为 int ≥1（enemy_air_exact_present 最少敌方 AIR 数）；
#   _MECH_ENGAGE_RANGE_FACTOR 仅新增诊断系数（默认 1.0），不改写 P4 fixed_firing_caution 语义。
_MECH_ROUTE_MODE: off
_MECH_MIN_OWN_COVERAGE: 0.5
_MECH_AA_MIN_ENEMY_AIR: 1
_MECH_ENGAGE_RANGE_FACTOR: 1.0
