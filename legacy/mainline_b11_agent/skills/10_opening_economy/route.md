# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-05/§3-2/§3-3
# 退场建议文案已迁 exit_conditions.md 软退出条款（§5 板/理由净化；理由只留条件事实）。
# 候选永不删除（D-USER-20261210-GATES-OPEN）：factory_invested 时降权 40 仍出候选。
# v1.6（B11-M0‴⁵ L10 败因归因）：60 分档去掉「extractors_n<2」特权——矿机被摧毁后
#   开局 Skill 会以 60 分长期霸占首位、抢占生产位（run10：f=34998/40702 extractors=1 时
#   10_opening_economy 回到 60 分第一，全局只被选 1 次的 40_production（58 分）被压住）。
#   补矿机职责移交 20_expansion 的 62 档（factories_n>=2 AND extractors_n<2）；
#   工厂已建成且矿机<2 时本 Skill 降到 44（仍出候选，不违反 GATES-OPEN）。
skill_id: 10_opening_economy
always_available: true
# trigger 恒真式（progress∈[0,1] 恒 >=0）：表达"D-USER-GATES-OPEN 候选永不删除"——
# 本 skill 在任何局面都出候选（60 或 40，由 score_rule 分支定分），退场走降权+软退出条款。
trigger: progress>=0
score_rule: progress<0.05 OR NOT factory_invested -> 60
score_rule: factory_invested AND extractors_n<2 -> 44
score_rule: factory_invested AND in_progress_factories_present -> 40
score_rule: factory_invested -> 40
score: 60
reason: 进度{opening_progress_pct} extractors={extractors_n} factories={factories_n}
reason_alt:2: 工厂已建成但矿机仅{extractors_n}个(被摧毁)→补矿机归 20_expansion(62档)，本 Skill 不再独占建造位
reason_alt:3: 工厂投资在途(在建/烂尾{in_progress_factories_n}座)→开局任务已完成
reason_alt:4: 建成工厂{factories_n}座在位→开局任务已完成
