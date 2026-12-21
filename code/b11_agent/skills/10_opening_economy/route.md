# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-05/§3-2/§3-3
# D3 修订（ARCH-20261216-LLM-SKILL-IMPROVEMENT v1.2.0，skills_data_revision: d3-20261216）：
# 限缩 D-USER-GATES-OPEN：progress>=0.10 AND extractors_n>=2 时本 skill 不再作为候选；
# 滞回回填最多 3 周期作为例外（always_available 仅为滞回回填白名单，不表示候选恒真；
# 降权 40 来自下方 score_rule）。缺失/未知 atom 保持 RC-m1（整条 RouteDecl 无效）。
# 退场建议文案已迁 exit_conditions.md 软退出条款（§5 板/理由净化；理由只留条件事实）。
skill_id: 10_opening_economy
always_available: true
# trigger 仅用代理/运行时都可测 atom（progress / extractors_n），不再恒真。
trigger: progress < 0.10 OR (extractors_n < 2 AND progress < 0.30)
score_rule: progress<0.05 OR extractors_n<2 OR NOT factory_invested -> 60
score_rule: factory_invested AND in_progress_factories_present -> 40
score_rule: factory_invested -> 40
score: 60
reason: 进度{opening_progress_pct} extractors={extractors_n} factories={factories_n}
reason_alt:2: 工厂投资在途(在建/烂尾{in_progress_factories_n}座)→开局任务已完成
reason_alt:3: 建成工厂{factories_n}座在位→开局任务已完成
