# 前置条件与冷却细则（80_logistics 子文档）
# skills_data_revision: d3-20261216（ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0 §4.2 b）
- 可修目标域（默认 legacy）: builder ∪ 工厂（landFactory/airFactory/seaFactory）。
  extractor/commandCenter 不在默认域（W7 证据：受损 extractor 长期无人修且 repair 均打在满血 builder 上）。
- 可选扩展域（extended，数据开关，默认不启用）: skills/_shared/unit_classes.md 的
  _REPAIRABLE_TYPES_EXTENDED = builder/landFactory/airFactory/seaFactory/extractor/refinery/
  commandCenter/turret/Turret；切换须另行审批（离线对比：repair 覆盖提升且 80_logistics 候选率
  增幅 ≤10pp 才可切），默认 legacy 行为不变。
- 大小写敏感匹配: strategy.py 以大小写敏感子串判定；小写 turret 不匹配 c_antiAirTurret，
  需显式 Turret token（不得声称小写 turret 匹配 c_antiAirTurret）。
- hp 门槛: hp/maxHp < 0.9（W7 旧 hints 0.95 误报满血 builder 已废除）。
- 冷却: repair 404 目标冷却 11250 帧（30s@374.9fps）；冷却期内该目标不进 damaged[] 候选。
- 黑名单: no_effect_blacklist 本局有效，路由器 P3 直接拒绝。
证据等级: L3（W7 病例：98 次 repair 调用→6 条 envelope，target 全为满血 builder#135/150/157/164）。
