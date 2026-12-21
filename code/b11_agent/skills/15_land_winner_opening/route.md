# route.md — 15_land_winner_opening（陆图胜方开局意图流，高权重候选）
# 仅作为 LLM 候选项与排序建议，不拦截/不强制任何选择。
# TASK-20261221-006 B3（2026-12-21 人类批准）：trigger 收紧为有界
# （progress<0.30 AND extractors_n<3），score_rule 88/82 与 base 70 不变。
skill_id: 15_land_winner_opening
always_available: true
trigger: progress < 0.30 AND extractors_n < 3
score_rule: progress<0.10 -> 88
score_rule: progress<0.20 -> 82
score: 70
reason: 陆图胜方开局流高权重候选：进度{opening_progress_pct} extractors={extractors_n}
