# 接战规则（70_combat_attack 子文档）
- 目标时效: attack_unit.target_id 只能取自本周期切片 enemies[]（提交时点真实可见）。
  敌>ENGAGE_RANGE 或目标不在切片 → 本周期不发 attack（OP4 判据；W7 i-000494 404 病例标定）。
- 接战半径: 敌距 idle 战斗单位 < ENGAGE_RANGE 才点名单攻；更远时用 attack_move 压近（一步/周期）。
- 空转防线: 位移为 0 时不得重复同参数 move/attack_move（OP5：连续 ≥5 条位移类且落点于
  质心 ±CIRCLE_RADIUS=70px 内 = 违规）。账本 last_receipts 可见上一步位移。
证据等级: L3（W7 三硬伤逐决策点证据 + duel 胜者 attack 频次回放取证）。
