# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-06/§3-2/§3-3
# 空矿全集继续作为普通扩张候选；高余额且工厂不足时，即使无空矿也提供第二工厂候选。
# 可行动性信息（敌情圈/折损）作为事实进 reason（{actionable_note}，建议尾巴已迁 SKILL.md §2）。
skill_id: 20_expansion
always_available: true
# 空矿用尽后仍允许入选：资金充足、工厂不足且有 idle builder 时建第 2 工厂。
trigger: credits>EXPAND_MIN AND progress>=0.05 AND (free_spots_n>0 OR (factories_n<2 AND idle_builder_present AND credits>FORCE_SPEND_LIMIT))
score_rule: factories_n<2 AND idle_builder_present AND credits>FORCE_SPEND_LIMIT -> 68
score_rule: credits>FORCE_SPEND_LIMIT -> 59
score: 50
reason: credits={credits}>EXPAND_MIN 空矿点={free_spots_n}{actionable_note}
reason_alt:1: credits={credits}>FORCE_SPEND_LIMIT 工厂={factories_n}<2 且 idle_builder={idle_builders_n}→扩张投资(有安全矿先补矿,无安全矿建第2工厂)
reason_alt:2: credits={credits}>EXPAND_MIN 空矿点={free_spots_n} >强制消费上限→加权(囤钱解药){actionable_note}
