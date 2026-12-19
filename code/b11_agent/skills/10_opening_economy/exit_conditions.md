# 退出条件细则（10_opening_economy）
# D3 修订（ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0，skills_data_revision: d3-20261216）
# 本文件是对 D-USER-GATES-OPEN 的修订/限缩（不是完全兼容）：
- 候选条件（route.md trigger）: progress < 0.10 OR extractors_n < 2
  · trigger 命中时本 Skill 作为候选，并按 route.md score_rule 降权 40（降权 40 来自 score_rule，
    不是 always_available）；
  · progress >= 0.10 AND extractors_n >= 2 时本 Skill 不再作为候选（route.md trigger 不命中）；
  · always_available: true 保留，其真实语义仅是滞回回填白名单（strategy.py rule_router 滞回电路），
    不表示候选恒真，也不与恒真 trigger 组合。
- 滞回回填例外: 当前 Skill 为 10_opening_economy 且本轮无候选时，滞回电路最多回填 3 个周期
  （config.SKILL_HOLD_CYCLES=3 且上限 3 周期）；超过后不再回填。
- 硬退出: extractors ≥ 2 且 factories ≥ 1 且进度 > 5%
- 软退出（让位，不销毁候选）: P0-P4 任一触发（90 应急/60 防御/70 接战/80 维修）→ 路由器把本 Skill 降权，
  经济半场由 20_expansion 接管
- 软退出·退场条款（M-05 迁入，原路由理由文案）：factory_invested（建成工厂≥1 或在建/烂尾工厂在场）
  且进度 ≥5% 且 extractors ≥2 时，开局任务已完成——建议退场切换生产/扩张（40_production/20_expansion
  接管主任务；D-USER 建议，不拦截：在 trigger 命中期间本 Skill 候选在场并按 score_rule 降权 40，
  最终决定权在指挥官）
- 禁止粘滞: 进度 ≥ 10% 且 extractors ≥ 2 后本 Skill 不再作为候选（route.md trigger 不命中；
  滞回回填最多 3 周期例外）
