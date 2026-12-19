# unit_classes.md — 单位类型标记表（ARCH-20261211-001 v1.1.0 §2 M-26，RC-m5）
# 数据表迁出 strategy.py:872-876（+ 出口层 _OUTLET_NON_COMBAT_TYPES/_TURRET_MARK）；
# 引擎逐行解析 KEY: value（逗号分隔标记，子串匹配语义与迁出前逐值一致）。
# 等值保证：本表值 == 迁出前 .py 常量逐值相同（C21c golden 钉死）。
# _NON_COMBAT_MARKS（回滚路径 tactical_hints 专用）随 M-22 byte-frozen 保留 .py，不迁（RC-m5）。
_BUILDING_MARKS: commandCenter, Factory, extractor, turret, wall, Antinuke, nuke, Fabricator, bunker, outpost
_FACTORY_TYPES: landFactory, airFactory, seaFactory
_EXTRACTOR_MARKS: extractor, refinery
_REPAIRABLE_TYPES: builder, landFactory, airFactory, seaFactory
_OUTLET_NON_COMBAT_TYPES: builder, scout
_TURRET_MARK: turret
