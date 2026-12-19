# 撤退规则（60_defense 子文档；空转修复的关键路径 §8.3）
触发: 己方战斗单位 hp/maxHp < 0.15
动作（分步）:
1. move(subjects=[该单位], point=基地方向距当前位置 200~400px) — queuePolicy replace
2. 停止接战: 不再下发 attack/attack_move/set_attack_mode(aggressive)
3. 每周期只走一步；读 ledger.last_receipts 确认位移 >0 才走下一步；
   位移为 0 时不得重复同参数 move（OP5 判据：连续 ≥5 条 move/attack_move 且全部落点
   于质心 ±CIRCLE_RADIUS(70px) 内 = 违规徘徊）
退出: hp 恢复 >0.5×max（builder 修复后）或威胁消失。
证据等级: L3（W7 病例 tank#57 hp=10 打转段 36 条 envelope 标定）。
