# route.md — 路由声明数据（引擎逐行解析 KEY: value；零执行代码）
# 批准链路：T-20261209-003 + ARCH-20261211-001 v1.1.0 §2 M-07/§3-2/§3-3
# P6 语义：idle_factories 为空时 idle CC 顶替出候选（{produce_body}=factory|CC顶替）；
# B05 让位分支（expand_ready ∧ credits>FSL → 维持基础分 45 不加权，让位 20_expansion）
# v1.5（B11-M0″ 败因归因 L3）：让位条件加「无在途工厂」——第 2 座工厂在建期间不再让位，
# 由本 Skill 连续产兵（建厂与产兵并行）；工厂数≥2 时 expand_ready 天然不成立 → 恒 58。
# 受 ECON_BOARD_ENABLED 门控（F-REV-3，单开关回滚到 58 加权）——门语义在 expand_ready atom 供给侧。
skill_id: 40_production
always_available: true
trigger: (idle_factories_n>0 OR idle_cc_trainable) AND credits>PRODUCE_MIN
score_rule: expand_ready AND credits>FORCE_SPEND_LIMIT AND NOT in_progress_factories_present -> 45
score_rule: credits>FORCE_SPEND_LIMIT -> 58
score: 45
reason: {produce_body} idle 且 credits={credits}>PRODUCE_MIN
reason_alt:1: {produce_body} idle 且 credits={credits}>PRODUCE_MIN >强制消费上限但扩张前置齐备(空矿/idle_builder/工厂<2)且无在途工厂→不加权让位 20_expansion(B05/B10/B15)
reason_alt:2: {produce_body} idle 且 credits={credits}>PRODUCE_MIN >强制消费上限→加权(囤钱解药)
