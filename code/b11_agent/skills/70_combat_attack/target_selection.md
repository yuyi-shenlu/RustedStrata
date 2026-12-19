# 点名优先级（70_combat_attack 子文档）
1. 敌战斗单位（距我方最近优先）
2. 敌经济建筑（extractor/工厂）
3. 敌 builder / commandCenter
约束: 只在切片 enemies[] 内选；优先 hp 最低可击杀目标；attack 点名 <8% 的行为占比是人类
对局参考（move 类 ~76%），attack_move 为主力推进手段。证据等级: L3。
