# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-06/§3-2/§3-3
# 空矿全集继续作为普通扩张候选；高余额且工厂不足时，即使无空矿也提供第二工厂候选。
# 可行动性信息（敌情圈/折损）作为事实进 reason（{actionable_note}，建议尾巴已迁 SKILL.md §2）。
# v1.5（B11-M0″ 败因归因 L3）：新增「工厂底座门」三档——
#   ①工厂数≥2 → 45（停止新建矿机；人类 L3：duel 工厂收敛 2-3 座后转 E2/E3/E4）；
#   ②工厂<2 且有在途工厂 → 55（建造进行中，让位 40_production 连续产兵）；
#   ③工厂<2 且无在途工厂且有 idle builder → 68（最高分：去建第 2 座 landFactory）。
# v1.6（B11-M0‴⁵ L10 败因归因）：新增「factories_n>=2 AND extractors_n<2 → 62」档——
#   旧档「factories_n>=2 → 45 停止新建矿机」在矿机被敌方摧毁后仍成立，导致矿机永远补不上
#   （run10：建 8 座建筑只活 1 座矿机，终局 extractorT1×1、combat=0）。矿机底座被打穿时
#   补矿机升为 62 档，仍高于 40_production(58) 与 10_opening_economy(44)。
skill_id: 20_expansion
always_available: true
# 空矿用尽后仍允许入选：资金充足、工厂不足且有 idle builder 时建第 2 工厂。
trigger: credits>EXPAND_MIN AND progress>=0.05 AND (free_spots_n>0 OR (factories_n<2 AND idle_builder_present AND credits>FORCE_SPEND_LIMIT))
score_rule: factories_n>=2 AND extractors_n<2 -> 62
score_rule: factories_n>=2 -> 45
score_rule: in_progress_factories_present AND factories_n<2 -> 55
score_rule: factories_n<2 AND idle_builder_present AND credits>FORCE_SPEND_LIMIT -> 68
score_rule: credits>FORCE_SPEND_LIMIT -> 59
score: 50
reason: credits={credits}>EXPAND_MIN 空矿点={free_spots_n} 工厂={factories_n} 矿机={extractors_n}{actionable_note}
reason_alt:1: 工厂={factories_n}≥2 但矿机仅{extractors_n}个(被摧毁)→补矿机优先(矿机底座被打穿)
reason_alt:2: 工厂={factories_n}≥2 矿机={extractors_n}→经济底座已成，停止新建矿机（转向产兵/引火塔/矿机升级）
reason_alt:3: 工厂={factories_n}<2 且在途工厂={in_progress_factories_n}→建造进行中，本周期让位 40_production 产兵
reason_alt:4: credits={credits}>FORCE_SPEND_LIMIT 工厂={factories_n}<2 矿机={extractors_n} 且 idle_builder={idle_builders_n}→扩张投资(矿机<2先补矿,矿机≥2建第2工厂)
reason_alt:5: credits={credits}>EXPAND_MIN 空矿点={free_spots_n} >强制消费上限→加权(囤钱解药){actionable_note}
