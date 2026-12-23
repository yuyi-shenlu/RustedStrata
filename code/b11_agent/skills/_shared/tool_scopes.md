# SKILL_TOOL_SCOPES — 每个 Skill 的动作建议范围（tools.py 读取，唯一出处，勿双维护）
# 格式: skill_id: tool1, tool2, ...
# 这是 LLM 决策指导，不是客户端拒绝门；结构性不支持的 reclaim/load_into/load_up/rally 不在工具集。
10_opening_economy: build, train, move, note, query
15_land_winner_opening: build, train, move, attack_move, attack_unit, patrol, stop, set_attack_mode, repair, upgrade, note, query
20_expansion: build, move, note, query
30_tech_upgrade: upgrade, note, query
40_production: train, note, query
50_recon: train, move, attack_move, patrol, note, query
60_defense: build, move, attack_move, stop, set_attack_mode, guard, note, query
70_combat_attack: attack_unit, attack_move, move, stop, set_attack_mode, note, query
75_raid: attack_unit, attack_move, move, stop, set_attack_mode, note, query
80_logistics: repair, move, stop, note, query
90_emergency: build, train, move, attack_move, stop, guard, note, query
99_fallback: note, query, move
