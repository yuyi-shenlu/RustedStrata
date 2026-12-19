# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-05/§3-2/§3-3
# 退场建议文案已迁 exit_conditions.md 软退出条款（§5 板/理由净化；理由只留条件事实）。
# 候选永不删除（D-USER-20261210-GATES-OPEN）：factory_invested 时降权 40 仍出候选。
skill_id: 10_opening_economy
always_available: true
# trigger 恒真式（progress∈[0,1] 恒 >=0）：表达"D-USER-GATES-OPEN 候选永不删除"——
# 本 skill 在任何局面都出候选（60 或 40，由 score_rule 分支定分），退场走降权+软退出条款。
trigger: progress>=0
score_rule: progress<0.05 OR extractors_n<2 OR NOT factory_invested -> 60
score_rule: factory_invested AND in_progress_factories_present -> 40
score_rule: factory_invested -> 40
score: 60
reason: 进度{opening_progress_pct} extractors={extractors_n} factories={factories_n}
reason_alt:2: 工厂投资在途(在建/烂尾{in_progress_factories_n}座)→开局任务已完成
reason_alt:3: 建成工厂{factories_n}座在位→开局任务已完成
